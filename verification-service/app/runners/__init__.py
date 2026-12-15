import hashlib
import math
import os

from ..config import Settings
from ..models import Tool
from ..sandbox import DockerSandbox, NoSandbox
from .apalache import ApalacheRunner
from .base import Runner, RunOutcome
from .tlaps import TLAPSRunner
from .tlc import TLCRunner

# Where the tools are inside the sandbox images (see sandbox/*/Dockerfile).
IMAGE_TLC_CLASSPATH = "/opt/tlc/tla2tools.jar:/opt/tlc/CommunityModules-deps.jar:/opt/tlc/tlaps"
IMAGE_APALACHE_JAR = "/opt/apalache/apalache.jar"
IMAGE_TLAPM = "/opt/tlapm/bin/tlapm"
IMAGE_TLAPM_COMMUNITY = "/opt/tlapm/community"

# Module libraries that scripts/download_tlc.sh puts next to tla2tools.jar.
# tla2tools.jar must come first, so its standard modules win over same-named ones.
LIBRARIES = ["CommunityModules-deps.jar", "tlaps"]


def build_runners(settings: Settings) -> dict[Tool, Runner]:
    """One runner per supported tool."""
    if settings.sandbox == "docker":
        return {
            Tool.tlc: TLCRunner(
                _docker_sandbox(settings, settings.tlc_image),
                IMAGE_TLC_CLASSPATH,
                "java",
                settings.tlc_workers,
            ),
            Tool.apalache: ApalacheRunner(
                # Apalache loads its bundled Z3 solver library from /scratch.
                _docker_sandbox(settings, settings.apalache_image, scratch_exec=True),
                IMAGE_APALACHE_JAR,
            ),
            Tool.tlaps: TLAPSRunner(
                # TLAPS is only built for Linux on x86-64; other machines emulate it.
                _docker_sandbox(settings, settings.tlaps_image, platform="linux/amd64"),
                IMAGE_TLAPM,
                IMAGE_TLAPM_COMMUNITY,
                # Use as many prover threads as the job has CPUs.
                threads=math.ceil(float(settings.sandbox_cpus)),
            ),
        }

    tools_dir = settings.tlc_jar.parent
    libraries = [str(tools_dir / lib) for lib in LIBRARIES if (tools_dir / lib).exists()]
    return {
        Tool.tlc: TLCRunner(
            NoSandbox(required_files=[settings.tlc_jar]),
            os.pathsep.join([str(settings.tlc_jar), *libraries]),
            settings.java_bin,
            settings.tlc_workers,
        ),
        Tool.apalache: ApalacheRunner(
            NoSandbox(required_files=[settings.apalache_jar]),
            str(settings.apalache_jar),
            settings.java_bin,
        ),
        Tool.tlaps: TLAPSRunner(
            NoSandbox(required_files=[settings.tlapm_dir / "bin" / "tlapm"]),
            str(settings.tlapm_dir / "bin" / "tlapm"),
            str(settings.tlapm_dir / "community"),
        ),
    }


def _docker_sandbox(
    settings: Settings, image: str, scratch_exec: bool = False, platform: str | None = None
) -> DockerSandbox:
    return DockerSandbox(
        image=image,
        memory=settings.sandbox_memory,
        cpus=settings.sandbox_cpus,
        pids_limit=settings.sandbox_pids_limit,
        scratch_size=settings.sandbox_scratch_size,
        scratch_exec=scratch_exec,
        platform=platform,
        docker_bin=settings.docker_bin,
        # One instance per data folder: it owns the jobs (and containers) in that folder.
        instance=hashlib.sha256(str(settings.data_dir).encode()).hexdigest()[:12],
    )


__all__ = ["ApalacheRunner", "Runner", "RunOutcome", "TLAPSRunner", "TLCRunner", "build_runners"]
