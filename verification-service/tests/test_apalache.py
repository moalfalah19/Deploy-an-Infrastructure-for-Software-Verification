"""Tests for Apalache jobs. Like the TLC tests, each runs once without a
sandbox and once in Docker, and is skipped where Apalache isn't installed."""

import json

import pytest

from app.models import ApalacheOptions
from app.runners.apalache import _error_messages, cfg_names, itf_value, parse_result, read_itf_trace
from tests.conftest import example_files, spec_files, wait_for

# Apalache needs a type annotation for every variable.
INT_VAR = "VARIABLE\n    \\* @type: Int;\n    x\n"


def submit(client, files, **fields) -> dict:
    r = client.post("/jobs", files=files, data={"tool": "apalache", **{k: str(v) for k, v in fields.items()}})
    assert r.status_code == 202, r.text
    return wait_for(client, r.json()["id"])


def tla_only(name: str) -> list:
    return [f for f in example_files(name) if f[1][0].endswith(".tla")]


def xs(job: dict) -> list:
    return [state["variables"]["x"] for state in job["result"]["trace"]]


def test_health_lists_apalache(apalache_client):
    assert apalache_client.get("/health").json()["tools"]["apalache"] is True


# --- the same examples that TLC checks ------------------------------------


def test_passing_spec_says_how_many_steps_were_checked(apalache_client):
    job = submit(apalache_client, example_files("counter-ok"), config="Counter.cfg")
    assert job["status"] == "passed"
    assert job["tool"] == "apalache"
    assert job["result"]["depth"] == 10
    assert job["result"]["summary"] == "No error found in executions of up to 10 steps."


def test_invariant_from_cfg_gives_counterexample(apalache_client):
    job = submit(apalache_client, example_files("counter-bug"), config="Counter.cfg")
    assert job["status"] == "failed"
    result = job["result"]
    assert result["violation"] == "invariant"
    assert result["property"] == "TypeOK"  # the name comes from the .cfg
    assert result["summary"] == "Invariant TypeOK is violated after 5 steps"
    assert xs(job) == [0, 1, 2, 3, 4, 5]
    assert [s["index"] for s in result["trace"]] == [1, 2, 3, 4, 5, 6]


def test_options_instead_of_cfg(apalache_client):
    job = submit(apalache_client, tla_only("counter-bug"), inv="TypeOK")
    assert job["status"] == "failed"
    assert job["config"] is None
    assert job["apalache"]["inv"] == ["TypeOK"]
    assert job["result"]["property"] == "TypeOK"


def test_checking_is_bounded_by_length(apalache_client):
    # The bug needs 5 steps. With length=3 Apalache can't see it, and says how far it looked.
    job = submit(apalache_client, tla_only("counter-bug"), inv="TypeOK", length=3)
    assert job["status"] == "passed"
    assert job["result"]["depth"] == 3


def test_deadlock(apalache_client):
    job = submit(apalache_client, tla_only("deadlock"))
    assert job["status"] == "failed"
    assert job["result"]["violation"] == "deadlock"
    assert xs(job) == [0, 1, 2, 3]


def test_no_deadlock_option(apalache_client):
    job = submit(apalache_client, tla_only("deadlock"), no_deadlock="true")
    assert job["status"] == "passed"
    assert "shorter" in job["result"]["summary"]


def test_temporal_property(apalache_client):
    spec = (
        "---- MODULE Live ----\nEXTENDS Integers\n" + INT_VAR
        + "Init == x = 0\nNext == x' = IF x < 2 THEN x + 1 ELSE x\nReaches5 == <>(x = 5)\n====\n"
    )
    job = submit(apalache_client, spec_files("Live", spec), temporal="Reaches5")
    assert job["status"] == "failed"
    assert job["result"]["violation"] == "property"
    assert job["result"]["property"] == "Reaches5"
    # Apalache's own bookkeeping variables are left out of the trace.
    assert all(set(s["variables"]) == {"x"} for s in job["result"]["trace"])


# --- type checking and errors ---------------------------------------------


def test_typecheck(apalache_client):
    job = submit(apalache_client, tla_only("counter-ok"), command="typecheck")
    assert job["status"] == "passed"
    assert job["result"]["summary"] == "Type check passed."


def test_type_error(apalache_client):
    spec = "---- MODULE Bad ----\nEXTENDS Integers\n" + INT_VAR + 'Init == x = "hello"\nNext == x\' = x + 1\n====\n'
    job = submit(apalache_client, spec_files("Bad", spec))
    assert job["status"] == "error"
    assert job["result"]["summary"] == "Type error in the TLA+ spec"
    assert "Bad.tla:6" in job["result"]["details"]
    assert "Int, Str" in job["result"]["details"]


def test_missing_type_annotation(apalache_client):
    spec = "---- MODULE Plain ----\nVARIABLE x\nInit == x = 0\nNext == x' = x\n====\n"
    job = submit(apalache_client, spec_files("Plain", spec))
    assert job["status"] == "error"
    assert "type annotation" in job["result"]["summary"]
    assert "VARIABLE x" in job["result"]["details"]


def test_parse_error_shows_uploaded_file_name(apalache_client):
    job = submit(apalache_client, tla_only("syntax-error"))
    assert job["status"] == "error"
    assert job["result"]["summary"] == "Could not parse the TLA+ spec"
    # Not the server's folder or the container's /spec path.
    assert job["result"]["details"].endswith("from file Broken.tla")


def test_unknown_invariant(apalache_client):
    job = submit(apalache_client, tla_only("counter-ok"), inv="Nope")
    assert job["status"] == "error"
    assert job["result"]["summary"] == "Configuration error"
    assert "Operator Nope not found" in job["result"]["details"]


def test_logs(apalache_client):
    job = submit(apalache_client, tla_only("counter-ok"), command="typecheck")
    logs = apalache_client.get(f"/jobs/{job['id']}/logs").text
    assert "Type checker [OK]" in logs


# --- inductive invariants: what Apalache can do and TLC can't -------------


def test_inductive_invariant_proof(apalache_client):
    files = example_files("inductive-invariant")
    steps = [
        dict(init="Init", inv="IndInv", length=0),    # Init => IndInv
        dict(init="IndInv", inv="IndInv", length=1),  # IndInv /\ Next => IndInv'
        dict(init="IndInv", inv="Safe", length=0),    # IndInv => Safe
    ]
    for step in steps:
        job = submit(apalache_client, files, spec="Even", **step)
        assert job["status"] == "passed", (step, job["result"])
        assert job["apalache"]["init"] == step["init"]


def test_invariant_that_is_not_inductive(apalache_client):
    job = submit(
        apalache_client, example_files("inductive-invariant"), spec="Even", init="NotSeven", inv="NotSeven", length=1
    )
    assert job["status"] == "failed"
    assert xs(job) == [5, 7]  # 5 is not 7, but one step later it is


# --- checking the form fields ---------------------------------------------


@pytest.mark.parametrize(
    "fields, message",
    [
        ({"tool": "tlc", "inv": "TypeOK"}, "only for tool=apalache: inv"),
        ({"tool": "tlc", "command": "typecheck"}, "only for tool=apalache: command"),
        ({"tool": "apalache", "command": "typecheck", "inv": "TypeOK"}, "can't be used with command=typecheck: inv"),
        ({"tool": "apalache", "inv": "--out-dir=/etc"}, "inv must be operator names"),
        ({"tool": "apalache", "inv": "A;rm"}, "inv must be operator names"),
        ({"tool": "apalache", "init": "Init --debug"}, "init must be an operator name"),
        ({"tool": "apalache", "next": "../Next"}, "next must be an operator name"),
    ],
)
def test_rejects_bad_options(apalache_client, fields, message):
    r = apalache_client.post("/jobs", files=example_files("counter-ok"), data=fields)
    assert r.status_code == 400
    assert message in r.json()["detail"]


def test_length_has_a_limit(apalache_client):
    r = apalache_client.post("/jobs", files=tla_only("counter-ok"), data={"tool": "apalache", "length": "100000"})
    assert r.status_code == 422


def test_several_modules_need_spec_field(apalache_client):
    files = tla_only("counter-ok") + tla_only("deadlock")
    r = apalache_client.post("/jobs", files=files, data={"tool": "apalache"})
    assert r.status_code == 400
    assert "spec" in r.json()["detail"]


def test_empty_fields_from_swagger_use_defaults(apalache_client):
    blank = {name: "" for name in ("spec", "config", "timeout_s", "init", "next", "inv", "temporal", "cinit", "length", "stretch")}
    job = submit(apalache_client, tla_only("counter-ok"), **blank)
    assert job["status"] == "passed"
    assert job["apalache"] == {
        "command": "check", "init": None, "next": None, "inv": [], "temporal": [],
        "cinit": None, "length": None, "no_deadlock": False,
    }


# --- reading Apalache's output (no Apalache needed) ------------------------


def test_itf_values_become_plain_json():
    state = {
        "count": {"#bigint": "12345678901234567890"},
        "seen": {"#set": [{"#bigint": "1"}, {"#bigint": "2"}]},
        "pair": {"#tup": [{"#bigint": "1"}, True]},
        "log": ["a", "b"],
        "rec": {"leader": "b", "term": {"#bigint": "2"}},
        "votes": {"#map": [["a", {"#bigint": "1"}]]},
        "grid": {"#map": [[{"#tup": ["a", {"#bigint": "1"}]}, True]]},
    }
    assert itf_value(state) == {
        "count": 12345678901234567890,
        "seen": [1, 2],
        "pair": [1, True],
        "log": ["a", "b"],
        "rec": {"leader": "b", "term": 2},
        "votes": {"a": 1},
        "grid": {"<<a, 1>>": True},
    }


def test_itf_trace_skips_constants_and_bookkeeping(tmp_path):
    trace = tmp_path / "violation.itf.json"
    trace.write_text(json.dumps({
        "params": ["N"],
        "vars": ["x", "__InLoop"],
        "states": [
            {"#meta": {"index": 0}, "N": {"#bigint": "3"}, "x": {"#bigint": "0"}, "__InLoop": False},
            {"#meta": {"index": 1}, "N": {"#bigint": "3"}, "x": {"#bigint": "1"}, "__InLoop": True},
        ],
    }))
    states = read_itf_trace(trace)
    assert [(s.index, s.variables) for s in states] == [(1, {"x": 0}), (2, {"x": 1})]
    assert read_itf_trace(tmp_path / "missing.json") == []


def test_error_messages_can_span_lines():
    output = (
        "Tuning:                                    I@11:30:06.784\n"
        "Parsing error: Syntax errors:\n*** Errors: 1\n\nIn module Broken\n"
        "Could not parse module Broken             E@11:30:07.148\n"
        "Checker has found an error                 I@11:30:07.174\n"
    )
    assert _error_messages(output) == [
        "Parsing error: Syntax errors:\n*** Errors: 1\nIn module Broken\nCould not parse module Broken"
    ]


def test_cfg_names():
    cfg = "SPECIFICATION Spec\nINVARIANTS\n  TypeOK (* a comment *) Safe\n\\* INVARIANT Hidden\nPROPERTY Live\nCHECK_DEADLOCK FALSE\n"
    assert cfg_names(cfg, {"INVARIANT", "INVARIANTS"}) == ["TypeOK", "Safe"]
    assert cfg_names(cfg, {"PROPERTY", "PROPERTIES"}) == ["Live"]


def test_unexpected_exit_code_keeps_the_last_output(tmp_path):
    outcome = parse_result(1, "line one\nException in thread main\n", tmp_path / "none.json", ApalacheOptions())
    assert outcome.status.value == "error"
    assert outcome.result.summary == "Apalache exited with code 1"
    assert "Exception in thread main" in outcome.result.details
