import hashlib
import os

from ..config import Settings
from ..models import Tool
from ..sandbox import DockerSandbox, NoSandbox
from .base import Runner, RunOutcome
from .tlc import TLCRunner

# Where the TLA+ tools are inside the sandbox image (see sandbox/tlc/Dockerfile).
IMAGE_TLC_CLASSPATH = "/opt/tlc/tla2tools.jar:/opt/tlc/CommunityModules-deps.jar:/opt/tlc/tlaps"

# Module libraries that scripts/download_tlc.sh puts next to tla2tools.jar.
# tla2tools.jar must come first, so its standard modules win over same-named ones.
LIBRARIES = ["CommunityModules-deps.jar", "tlaps"]


def build_runners(settings: Settings) -> dict[Tool, Runner]:
    """One runner per supported tool."""
    if settings.sandbox == "docker":
        sandbox = DockerSandbox(
            image=settings.tlc_image,
            memory=settings.sandbox_memory,
            cpus=settings.sandbox_cpus,
            pids_limit=settings.sandbox_pids_limit,
            scratch_size=settings.sandbox_scratch_size,
            docker_bin=settings.docker_bin,
            # One instance per data folder: it owns the jobs (and containers) in that folder.
            instance=hashlib.sha256(str(settings.data_dir).encode()).hexdigest()[:12],
        )
        tlc = TLCRunner(sandbox, IMAGE_TLC_CLASSPATH, "java", settings.tlc_workers)
    else:
        tools_dir = settings.tlc_jar.parent
        libraries = [str(tools_dir / lib) for lib in LIBRARIES if (tools_dir / lib).exists()]
        tlc = TLCRunner(
            NoSandbox(required_files=[settings.tlc_jar]),
            os.pathsep.join([str(settings.tlc_jar), *libraries]),
            settings.java_bin,
            settings.tlc_workers,
        )
    return {Tool.tlc: tlc}


__all__ = ["Runner", "RunOutcome", "TLCRunner", "build_runners"]
