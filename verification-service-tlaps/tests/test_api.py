from tests.conftest import EXAMPLES, example_files, make_client, spec_files, wait_for, zip_of


def test_health(client, sandbox):
    health = client.get("/health").json()
    assert health["status"] == "ok"
    assert health["sandbox"] == sandbox
    assert health["tools"]["tlc"] is True


# --- end-to-end with TLC -------------------------------------------------


def test_passing_spec(client):
    r = client.post("/jobs", files=example_files("counter-ok"))
    assert r.status_code == 202
    job = wait_for(client, r.json()["id"])
    assert job["status"] == "passed"
    assert job["spec"] == "Counter.tla"
    assert job["result"]["distinct_states"] == 5


def test_invariant_violation_returns_counterexample(client):
    job = wait_for(client, client.post("/jobs", files=example_files("counter-bug")).json()["id"])
    assert job["status"] == "failed"
    result = job["result"]
    assert result["violation"] == "invariant"
    assert result["property"] == "TypeOK"
    assert [s["variables"]["x"] for s in result["trace"]] == [0, 1, 2, 3, 4, 5]
    assert result["trace"][1]["action"] == "Next"


def test_deadlock(client):
    job = wait_for(client, client.post("/jobs", files=example_files("deadlock")).json()["id"])
    assert job["status"] == "failed"
    assert job["result"]["violation"] == "deadlock"
    assert job["result"]["trace"][-1]["variables"] == {"x": 3}


def test_parse_error(client):
    job = wait_for(client, client.post("/jobs", files=example_files("syntax-error")).json()["id"])
    assert job["status"] == "error"
    assert "line 3, column 15" in job["result"]["details"]


def test_logs(client):
    job_id = client.post("/jobs", files=example_files("counter-ok")).json()["id"]
    wait_for(client, job_id)
    r = client.get(f"/jobs/{job_id}/logs")
    assert r.status_code == 200
    assert "No error has been found" in r.text


def test_zip_upload_with_top_level_folder(client):
    src = EXAMPLES / "counter-ok"
    files = zip_of({f"myspec/{p.name}": p.read_text() for p in src.iterdir()} | {"myspec/README.md": "hi"})
    job = wait_for(client, client.post("/jobs", files=files).json()["id"])
    assert job["status"] == "passed"


def test_timeout(client):
    spec = "---- MODULE Big ----\nEXTENDS Naturals\nVARIABLE x\nInit == x = 0\nNext == x' = x + 1\n====\n"
    r = client.post("/jobs", files=spec_files("Big", spec), data={"timeout_s": "3"})
    job = wait_for(client, r.json()["id"])
    assert job["status"] == "timeout"


# --- input validation ---------------------------------------------------


def test_rejects_other_file_types(client):
    r = client.post("/jobs", files=[("files", ("run.sh", b"rm -rf /"))])
    assert r.status_code == 400


def test_rejects_zip_slip(client):
    r = client.post("/jobs", files=zip_of({"../../evil.tla": "x"}))
    assert r.status_code == 400
    assert "Unsafe path" in r.json()["detail"]


def test_config_must_stay_inside_job_folder(client):
    r = client.post("/jobs", files=example_files("counter-ok"), data={"config": "../Counter.cfg"})
    assert r.status_code == 400


def test_several_modules_need_spec_field(client):
    files = [
        ("files", ("A.tla", "---- MODULE A ----\n====\n")),
        ("files", ("B.tla", "---- MODULE B ----\n====\n")),
    ]
    r = client.post("/jobs", files=files)
    assert r.status_code == 400
    assert "spec" in r.json()["detail"]


def test_upload_size_limit(tmp_path, sandbox):
    with make_client(tmp_path, sandbox, max_upload_bytes=100) as client:
        r = client.post("/jobs", files=[("files", ("A.tla", "x" * 200))])
    assert r.status_code == 400


def test_unknown_job(client):
    assert client.get("/jobs/" + "0" * 32).status_code == 404
    assert client.get("/jobs/not-a-job-id").status_code == 404


def test_api_key(tmp_path):
    with make_client(tmp_path, "none", api_token="secret") as client:
        assert client.get("/jobs").status_code == 401
        assert client.get("/jobs", headers={"X-API-Key": "wrong"}).status_code == 401
        assert client.get("/jobs", headers={"X-API-Key": "secret"}).status_code == 200
        assert client.get("/health").status_code == 200  # health stays public


def test_swagger_form_has_file_pickers_and_empty_fields(client):
    form = client.get("/openapi.json").json()["components"]["schemas"]["Body_submit_job_jobs_post"]
    assert form["properties"]["files"]["items"] == {"type": "string", "format": "binary"}
    for name in ("spec", "config", "timeout_s", "init", "next", "inv", "temporal", "cinit", "length", "stretch"):
        assert form["properties"][name]["examples"] == [""]


def test_empty_optional_fields_use_defaults(client):
    # Swagger UI sends empty strings for fields left blank.
    r = client.post("/jobs", files=example_files("counter-ok"), data={"spec": "", "config": "", "timeout_s": ""})
    assert r.status_code == 202
    assert (r.json()["spec"], r.json()["config"], r.json()["timeout_s"]) == ("Counter.tla", "Counter.cfg", 300)


def test_community_modules_and_tlaps_are_available(client):
    spec = """---- MODULE Libs ----
EXTENDS Naturals, SequencesExt, FiniteSetsExt, Functions, TLAPS
VARIABLE x
Init == x = 0
Next == x' = (x + 1) % 3
Inv == x \\in 0..2 /\\ Reverse(<<1, 2>>) = <<2, 1>> /\\ Max({1, 2}) = 2
THEOREM Init => Inv OBVIOUS
====
"""
    job = wait_for(client, client.post("/jobs", files=spec_files("Libs", spec, "INIT Init\nNEXT Next\nINVARIANT Inv\n")).json()["id"])
    assert job["status"] == "passed", job["result"]


def test_missing_module_error_says_which_module(client):
    spec = "---- MODULE Miss ----\nEXTENDS Nowhere\nVARIABLE x\nInit == x = 0\nNext == x' = x\n====\n"
    job = wait_for(client, client.post("/jobs", files=spec_files("Miss", spec)).json()["id"])
    assert job["status"] == "error"
    assert "Cannot find source file for module Nowhere" in job["result"]["details"]


def test_swagger_defaults_for_apalache_dropdowns_dont_affect_tlc(client):
    # Swagger UI always sends the selected value of a dropdown. The Apalache-only
    # dropdowns must default to values that mean "not used".
    form = client.get("/openapi.json").json()["components"]["schemas"]["Body_submit_job_jobs_post"]
    assert form["properties"]["command"]["default"] == "check"
    assert form["properties"]["no_deadlock"]["default"] is False

    r = client.post("/jobs", files=example_files("counter-ok"), data={"command": "check", "no_deadlock": "false"})
    assert r.status_code == 202
    assert r.json()["tool"] == "tlc"
    assert r.json()["apalache"] is None
