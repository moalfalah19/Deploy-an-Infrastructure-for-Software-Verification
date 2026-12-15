"""Tests for TLAPS jobs. Like the other tools, each runs once without a sandbox
and once in Docker, and is skipped where TLAPS isn't installed."""

import pytest

from app.models import TLAPSOptions
from app.runners.tlaps import TLAPSRunner, parse_proof, parse_result, toolbox_messages
from app.sandbox import ToolPaths
from tests.conftest import example_files, spec_files, wait_for


def submit(client, files, **fields) -> dict:
    r = client.post("/jobs", files=files, data={"tool": "tlaps", **{k: str(v) for k, v in fields.items()}})
    assert r.status_code == 202, r.text
    return wait_for(client, r.json()["id"])


def module(name: str, body: str) -> list:
    return [("files", (f"{name}.tla", f"---- MODULE {name} ----\n{body}\n====\n"))]


def test_health_lists_tlaps(tlaps_client):
    assert tlaps_client.get("/health").json()["tools"]["tlaps"] is True


# --- the proof examples ----------------------------------------------------


def test_correct_proof(tlaps_client):
    job = submit(tlaps_client, example_files("inductive-invariant"), spec="EvenProof")
    assert job["status"] == "passed"
    assert job["tool"] == "tlaps"
    assert job["config"] is None
    assert job["result"]["summary"] == "All 8 proof obligations proved."
    assert job["result"]["proof"]["obligations"] == job["result"]["proof"]["proved"] == 8


def test_wrong_proof_says_which_step_failed(tlaps_client):
    job = submit(tlaps_client, example_files("inductive-invariant"), spec="EvenProofWrong")
    assert job["status"] == "failed"
    result = job["result"]
    assert result["violation"] == "proof"
    assert result["summary"] == "1 of 6 proof obligations could not be proved."
    assert result["proof"]["failed"] == 1
    failed = result["proof"]["failed_obligations"][0]
    assert failed["location"] == "EvenProofWrong.tla line 13, col 3 to line 13, col 5"
    assert "x' = x + 2" in failed["obligation"]
    assert failed["attempts"], "the provers that tried it"


def test_incomplete_proof_is_not_a_pass(tlaps_client):
    # Without --strict, tlapm would report this as "All 1 obligation proved".
    files = module("Gap", (
        "EXTENDS Naturals, TLAPS\n"
        "THEOREM T1 == \\A n \\in Nat : n + 0 = n\n  OBVIOUS\n"
        "THEOREM T2 == \\A n \\in Nat : n * 1 = n\n  OMITTED\n"
        "THEOREM T3 == \\A n \\in Nat : n >= 0"
    ))
    job = submit(tlaps_client, files)
    assert job["status"] == "failed"
    assert job["result"]["violation"] == "incomplete"
    assert job["result"]["summary"] == "The proof is incomplete: 1 missing and 1 omitted proof step(s)."
    steps = {s["kind"]: s["location"] for s in job["result"]["proof"]["incomplete_steps"]}
    assert steps == {"missing": "Gap.tla line 7, col 36", "omitted": "Gap.tla line 6, col 3 to col 9"}


def test_libraries_are_available(tlaps_client):
    # SequencesExt is a Community Module; FiniteSetTheorems is from the TLAPS library.
    files = module("Libs", (
        "EXTENDS Naturals, SequencesExt, FiniteSetTheorems, TLAPS\n"
        "THEOREM Reverse(<<1, 2>>) = <<2, 1>>\n  BY DEF Reverse\n"
        "THEOREM ASSUME NEW S, IsFiniteSet(S) PROVE IsFiniteSet(S \\cup {})\n  OBVIOUS"
    ))
    job = submit(tlaps_client, files)
    assert job["status"] == "passed", job["result"]


def test_module_without_proofs(tlaps_client):
    job = submit(tlaps_client, module("Plain", "EXTENDS Naturals\nVARIABLE x\nInit == x = 0"))
    assert job["status"] == "passed"
    assert job["result"]["summary"] == "No proof obligations: the module has no proofs to check."


# --- errors ----------------------------------------------------------------


def test_parse_error(tlaps_client):
    files = [f for f in example_files("syntax-error") if f[1][0].endswith(".tla")]
    job = submit(tlaps_client, files)
    assert job["status"] == "error"
    assert job["result"]["summary"] == "Could not parse the TLA+ spec"
    assert 'File "Broken.tla", line 3' in job["result"]["details"]
    assert "./" not in job["result"]["details"]
    assert "Called from" not in job["result"]["details"]  # no OCaml stack trace
    assert job["result"]["proof"] is None


def test_unknown_module(tlaps_client):
    job = submit(tlaps_client, module("Miss", "EXTENDS Nowhere\nTHEOREM TRUE OBVIOUS"))
    assert job["status"] == "error"
    assert job["result"]["summary"] == "Could not find a module the spec uses"
    assert 'Unknown module "Nowhere"' in job["result"]["details"]


def test_timeout_reports_progress(tlaps_client):
    # stretch=50 lets SMT try the unprovable step for 250 s; the job stops after 5 s.
    job = submit(tlaps_client, example_files("inductive-invariant"), spec="EvenProofWrong", stretch=50, timeout_s=5)
    assert job["status"] == "timeout"
    assert job["result"]["summary"].startswith("TLAPS did not finish within 5 seconds")
    assert job["result"]["proof"]["obligations"] == 6


# --- form fields -----------------------------------------------------------


def test_stretch_is_recorded(tlaps_client):
    job = submit(tlaps_client, example_files("inductive-invariant"), spec="EvenProof", stretch=2.5)
    assert job["status"] == "passed"
    assert job["tlaps"] == {"stretch": 2.5}


@pytest.mark.parametrize(
    "fields, code, message",
    [
        ({"tool": "tlaps", "config": "Counter.cfg"}, 400, "does not use a .cfg"),
        ({"tool": "tlc", "stretch": "5"}, 400, "only for tool=tlaps: stretch"),
        ({"tool": "apalache", "stretch": "5"}, 400, "only for tool=tlaps: stretch"),
        ({"tool": "tlaps", "inv": "TypeOK"}, 400, "only for tool=apalache: inv"),
        ({"tool": "tlaps", "stretch": "0"}, 422, "greater than 0"),
        ({"tool": "tlaps", "stretch": "1000"}, 422, "less than or equal to 100"),
    ],
)
def test_rejects_bad_fields(tlaps_client, fields, code, message):
    r = tlaps_client.post("/jobs", files=example_files("counter-ok"), data=fields)
    assert r.status_code == code
    assert message in str(r.json()["detail"])


# --- the tlapm command and its output (no TLAPS needed) ----------------------


def test_command_always_uses_strict(tmp_path):
    paths = ToolPaths(spec="/spec", out="/out", scratch="/scratch")
    runner = TLAPSRunner(sandbox=None, tlapm="/opt/tlapm/bin/tlapm", community_dir="/opt/tlapm/community", threads=2)
    cmd = runner.command("Spec.tla", TLAPSOptions(stretch=5), paths)
    assert cmd[:2] == ["/opt/tlapm/bin/tlapm", "--strict"]
    assert cmd[cmd.index("--cache-dir") + 1] == "/scratch/tlapm-cache"  # /spec is read-only
    assert cmd[cmd.index("-I") + 1] == "/opt/tlapm/community"
    assert cmd[cmd.index("--threads") + 1] == "2"
    assert cmd[cmd.index("--stretch") + 1] == "5"
    assert cmd[-1] == "Spec.tla"


OUTPUT = """\
@!!BEGIN
@!!type:obligationsnumber
@!!count:3
@!!END

@!!BEGIN
@!!type:obligation
@!!id:1
@!!loc:5:3:5:9
@!!status:proved
@!!prover:smt
@!!END

@!!BEGIN
@!!type:obligation
@!!id:2
@!!loc:7:3:7:5
@!!status:failed
@!!prover:smt
@!!reason:timeout
@!!obl:
ASSUME NEW VARIABLE x
PROVE  x' = x

@!!END

@!!BEGIN
@!!type:obligation
@!!id:2
@!!loc:7:3:7:5
@!!status:proved
@!!prover:zenon
@!!END

@!!BEGIN
@!!type:obligation
@!!id:3
@!!loc:9:3:9:5
@!!status:failed
@!!prover:isabelle
@!!reason:false
@!!obl:
ASSUME NEW VARIABLE x
PROVE  FALSE
@!!END
Missing proof at File "./Spec.tla", line 12, character 20
"""


def test_toolbox_messages():
    messages = toolbox_messages(OUTPUT)
    assert messages[0] == {"type": "obligationsnumber", "count": "3"}
    assert messages[2]["obl"] == "ASSUME NEW VARIABLE x\nPROVE  x' = x"


def test_last_status_of_an_obligation_counts():
    proof = parse_proof(OUTPUT, "Spec.tla")
    assert (proof.obligations, proof.proved, proof.failed) == (3, 2, 1)  # SMT failed on 2, then Zenon proved it
    failed = proof.failed_obligations[0]
    assert failed.location == "Spec.tla line 9, col 3 to line 9, col 5"
    assert [(a.prover, a.reason) for a in failed.attempts] == [("isabelle", "false")]
    assert [(s.kind, s.location) for s in proof.incomplete_steps] == [("missing", "Spec.tla line 12, col 20")]


def test_exit_codes():
    assert parse_result(0, "", "Spec.tla").status.value == "passed"
    failed = parse_result(10, OUTPUT, "Spec.tla").result
    assert failed.violation == "proof"
    assert failed.summary == (
        "1 of 3 proof obligations could not be proved; "
        "the proof is incomplete: 1 missing proof step(s)."
    )
    error = parse_result(3, 'File "./X.tla", line 2, characters 9-15:\nError: Unknown module "Y"\n'
                            "Raised at Stdlib.failwith in file \"stdlib.ml\"\n", "X.tla").result
    assert error.details == 'File "X.tla", line 2, characters 9-15:\nError: Unknown module "Y"'
    assert parse_result(2, "something odd", "X.tla").result.summary == "TLAPS exited with code 2"
