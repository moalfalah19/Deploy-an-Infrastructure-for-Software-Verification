import io
import shutil
import subprocess
import time
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.sandbox import DockerSandbox

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
TLC_JAR = ROOT / "tools" / "tla2tools.jar"
APALACHE_JAR = ROOT / "tools" / "apalache" / "lib" / "apalache.jar"
TLAPM_HOST_DIR = ROOT / "tools" / "tlapm-host"
TLC_IMAGE = Settings.from_env().tlc_image
APALACHE_IMAGE = Settings.from_env().apalache_image
TLAPS_IMAGE = Settings.from_env().tlaps_image

HAVE_LOCAL_TLC = TLC_JAR.is_file() and shutil.which("java") is not None
HAVE_DOCKER_TLC = DockerSandbox(image=TLC_IMAGE).available()
HAVE_APALACHE = {
    "none": APALACHE_JAR.is_file() and shutil.which("java") is not None,
    "docker": DockerSandbox(image=APALACHE_IMAGE).available(),
}


def _tlapm_runs(tlapm: Path) -> bool:
    # The binary can exist and still not run here (another OS, or a too old glibc).
    try:
        return subprocess.run([tlapm, "--version"], capture_output=True, timeout=30).returncode == 0
    except OSError:
        return False


HAVE_TLAPS = {
    "none": _tlapm_runs(TLAPM_HOST_DIR / "bin" / "tlapm"),
    "docker": DockerSandbox(image=TLAPS_IMAGE).available(),
}

needs_docker = pytest.mark.skipif(
    not HAVE_DOCKER_TLC,
    reason=f"needs Docker and the {TLC_IMAGE} image (run scripts/build_sandbox.sh)",
)


def make_client(tmp_path: Path, sandbox: str, **overrides) -> TestClient:
    settings = replace(
        Settings.from_env(),
        data_dir=tmp_path / "data",
        tlc_jar=TLC_JAR,
        apalache_jar=APALACHE_JAR,
        tlapm_dir=TLAPM_HOST_DIR,
        tlc_workers="1",
        sandbox=sandbox,
        **overrides,
    )
    return TestClient(create_app(settings))


@pytest.fixture(
    params=[
        pytest.param(
            "none",
            marks=pytest.mark.skipif(not HAVE_LOCAL_TLC, reason="needs Java and tools/tla2tools.jar"),
        ),
        pytest.param("docker", marks=needs_docker),
    ]
)
def sandbox(request) -> str:
    """Runs a test once per sandbox mode: directly on the host, and in Docker."""
    return request.param


@pytest.fixture
def client(tmp_path, sandbox):
    with make_client(tmp_path, sandbox) as c:
        yield c


@pytest.fixture
def apalache_client(client, sandbox):
    """Like `client`, for tests that need Apalache in that sandbox mode."""
    if not HAVE_APALACHE[sandbox]:
        pytest.skip("needs Apalache (run scripts/build_sandbox.sh or scripts/download_apalache.sh)")
    return client


@pytest.fixture
def tlaps_client(client, sandbox):
    """Like `client`, for tests that need TLAPS in that sandbox mode."""
    if not HAVE_TLAPS[sandbox]:
        pytest.skip("needs TLAPS (run scripts/build_sandbox.sh, or scripts/download_tlaps.sh host)")
    return client


def example_files(name: str) -> list:
    return [("files", (p.name, p.read_bytes())) for p in sorted((EXAMPLES / name).iterdir())]


def spec_files(name: str, tla: str, cfg: str = "INIT Init\nNEXT Next\n") -> list:
    return [("files", (f"{name}.tla", tla)), ("files", (f"{name}.cfg", cfg))]


def zip_of(entries: dict[str, str]) -> list:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return [("files", ("spec.zip", buf.getvalue()))]


def wait_for(client: TestClient, job_id: str, timeout: float = 120) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/jobs/{job_id}").json()
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.2)
    raise AssertionError(f"job {job_id} did not finish")
