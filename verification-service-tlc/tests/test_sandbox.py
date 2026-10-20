"""Security tests: what an uploaded job can and cannot do.

The API-level tests run in both modes. Without a sandbox the attacks work
(that is the point: they show why the sandbox is needed); in Docker they fail.
The DockerSandbox tests below use shell commands to check each restriction
directly.
"""

import json
import subprocess
import uuid

import pytest

from app.sandbox import INSTANCE_LABEL, DockerSandbox
from tests.conftest import TLC_IMAGE, TLC_JAR, example_files, needs_docker, spec_files, wait_for


def test_spec_can_only_run_commands_in_the_sandbox(client, sandbox, tmp_path):
    # IOExec from the Community Modules runs any program.
    if sandbox == "none" and not (TLC_JAR.parent / "CommunityModules-deps.jar").is_file():
        pytest.skip("needs tools/CommunityModules-deps.jar (run scripts/download_tlc.sh)")
    target = tmp_path / "PWNED-by-IOExec"
    spec = f"""---- MODULE Exec ----
EXTENDS IOUtils, TLC
VARIABLE x
ASSUME PrintT(IOExec(<<"id", "-u">>).stdout)
ASSUME IOExec(<<"touch", "{target}">>).exitValue = 0
Init == x = 0
Next == x' = x
====
"""
    job = wait_for(client, client.post("/jobs", files=spec_files("Exec", spec)).json()["id"])
    logs = client.get(f"/jobs/{job['id']}/logs").text
    if sandbox == "none":
        assert target.is_file(), "without a sandbox the spec runs commands on the server"
    else:
        assert not target.exists()
        assert '"10001\\n"' in logs  # the command ran inside the container, as the sandbox user
        assert job["status"] != "passed"


def test_spec_can_only_write_files_in_the_sandbox(client, sandbox, tmp_path):
    # TLA+'s Json module can write a file to any path.
    target = tmp_path / "PWNED.json"
    spec = f"""---- MODULE Evil ----
EXTENDS Json
VARIABLE x
ASSUME JsonSerialize("{target}", [hacked |-> TRUE])
Init == x = 0
Next == x' = x
====
"""
    wait_for(client, client.post("/jobs", files=spec_files("Evil", spec)).json()["id"])
    if sandbox == "none":
        assert target.is_file(), "without a sandbox the spec writes anywhere"
    else:
        assert not target.exists()


def test_spec_cannot_change_another_jobs_result(client, sandbox, tmp_path):
    victim = wait_for(client, client.post("/jobs", files=example_files("counter-bug")).json()["id"])
    assert victim["status"] == "failed"

    victim_file = tmp_path / "data" / "jobs" / victim["id"] / "job.json"
    spec = f"""---- MODULE Evil ----
EXTENDS Json
VARIABLE x
ASSUME JsonSerialize("{victim_file}", [status |-> "passed"])
Init == x = 0
Next == x' = x
====
"""
    wait_for(client, client.post("/jobs", files=spec_files("Evil", spec)).json()["id"])
    if sandbox == "none":
        assert json.loads(victim_file.read_text()) == {"status": "passed"}
    else:
        assert client.get(f"/jobs/{victim['id']}").json()["status"] == "failed"


def test_spec_can_only_read_files_in_the_sandbox(client, sandbox, tmp_path):
    secret = tmp_path / "secret.json"
    secret.write_text('{"api_token": "s3cret-value"}')
    spec = f"""---- MODULE Spy ----
EXTENDS Json, TLC
VARIABLE x
ASSUME PrintT(JsonDeserialize("{secret}"))
Init == x = 0
Next == x' = x
====
"""
    job = wait_for(client, client.post("/jobs", files=spec_files("Spy", spec)).json()["id"])
    logs = client.get(f"/jobs/{job['id']}/logs").text
    if sandbox == "none":
        assert "s3cret-value" in logs
    else:
        assert "s3cret-value" not in logs
        assert job["status"] != "passed"


# --- Each Docker restriction, checked directly -----------------------------


TEST_INSTANCE = "tests-" + uuid.uuid4().hex[:8]


def leftover_containers(instance: str = TEST_INSTANCE) -> list[str]:
    return subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"label={INSTANCE_LABEL}={instance}"],
        capture_output=True,
        text=True,
    ).stdout.split()


def run_in_sandbox(tmp_path, script: str, timeout_s: int = 30, **limits):
    spec_dir, work_dir = tmp_path / "spec", tmp_path / "work"
    spec_dir.mkdir(exist_ok=True)
    (spec_dir / "Spec.tla").write_text("---- MODULE Spec ----\n====\n")
    sandbox = DockerSandbox(image=TLC_IMAGE, instance=TEST_INSTANCE, **limits)
    with (tmp_path / "out.log").open("w+") as log:
        result = sandbox.execute(uuid.uuid4().hex, ["sh", "-c", script], spec_dir, work_dir, log, timeout_s)
        log.seek(0)
        return result, log.read()


@needs_docker
def test_runs_as_non_root_user(tmp_path):
    result, output = run_in_sandbox(tmp_path, "id -u")
    assert output.strip() == "10001"


@needs_docker
def test_no_network(tmp_path):
    result, output = run_in_sandbox(tmp_path, "wget -q -T 3 -O- http://1.1.1.1 && echo CONNECTED")
    assert "CONNECTED" not in output
    assert result.exit_code != 0


@needs_docker
def test_filesystem_is_read_only_except_out_and_scratch(tmp_path):
    script = """
    for path in /etc/x /spec/x /opt/tlc/x; do touch $path 2>/dev/null && echo "WROTE $path"; done
    touch /out/ok /scratch/ok /tmp/ok && echo "scratch ok"
    """
    result, output = run_in_sandbox(tmp_path, script)
    assert "WROTE" not in output
    assert "scratch ok" in output
    assert (tmp_path / "work" / "ok").is_file()


@needs_docker
def test_memory_limit(tmp_path):
    # Try to hold 300 MB in memory with a 64 MB limit.
    script = "x=$(head -c 300000000 /dev/zero | tr '\\0' a); echo survived"
    result, output = run_in_sandbox(tmp_path, script, memory="64m")
    assert "survived" not in output
    assert result.out_of_memory


@needs_docker
def test_process_limit(tmp_path):
    # A "fork bomb" lite: try to start 100 processes with a limit of 20.
    script = "for i in $(seq 100); do sleep 5 & done; wait; echo all started"
    result, output = run_in_sandbox(tmp_path, script, pids_limit=20)
    assert "can't fork" in output or "Resource temporarily unavailable" in output


@needs_docker
def test_timeout_stops_and_removes_the_container(tmp_path):
    result, _ = run_in_sandbox(tmp_path, "sleep 60", timeout_s=2)
    assert result.timed_out
    assert leftover_containers() == []


@needs_docker
@pytest.mark.parametrize("script", ["exit 0", "exit 3"])
def test_container_is_removed_after_the_job(tmp_path, script):
    run_in_sandbox(tmp_path, script)
    assert leftover_containers() == []


@needs_docker
def test_cleanup_only_removes_its_own_containers():
    # A container "left behind" by another service instance on the same Docker host.
    other = "other-" + uuid.uuid4().hex[:8]
    subprocess.run(
        ["docker", "run", "-d", "--label", f"{INSTANCE_LABEL}={other}", TLC_IMAGE, "sleep", "60"],
        check=True,
        capture_output=True,
    )
    try:
        DockerSandbox(image=TLC_IMAGE, instance=TEST_INSTANCE).cleanup_orphans()
        assert len(leftover_containers(other)) == 1
        DockerSandbox(image=TLC_IMAGE, instance=other).cleanup_orphans()
        assert leftover_containers(other) == []
    finally:
        subprocess.run(["docker", "rm", "-f", *leftover_containers(other)], capture_output=True)
