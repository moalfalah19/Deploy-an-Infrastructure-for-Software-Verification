"""Service settings, read from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    # Where job folders (uploaded spec, logs, result) are stored.
    data_dir: Path
    # Path to tla2tools.jar (see scripts/download_tlc.sh).
    tlc_jar: Path
    java_bin: str
    # TLC worker threads per job: a number, or "auto" for one per CPU core.
    tlc_workers: str
    # Path to apalache.jar (see scripts/download_apalache.sh). Only used with sandbox "none".
    apalache_jar: Path
    # TLAPS folder (see scripts/download_tlaps.sh host). Only used with sandbox "none".
    tlapm_dir: Path
    # "docker" runs every job in a locked-down container (see app/sandbox.py).
    # "none" runs tools directly on the server: only for local development.
    sandbox: str
    docker_bin: str
    tlc_image: str
    apalache_image: str
    tlaps_image: str
    # Limits for each sandboxed job.
    sandbox_memory: str
    sandbox_cpus: str
    sandbox_pids_limit: int
    sandbox_scratch_size: str
    default_timeout_s: int
    max_timeout_s: int
    # Upper bound on the total size of the uploaded files (after unzipping).
    max_upload_bytes: int
    # How many verification jobs may run at the same time. Extra jobs wait as "queued".
    max_concurrent_jobs: int
    # If set, clients must send this value in the X-API-Key header.
    api_token: str | None

    def __post_init__(self):
        if self.sandbox not in ("docker", "none"):
            raise ValueError(f"VERIFY_SANDBOX must be 'docker' or 'none', not {self.sandbox!r}")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data_dir=Path(os.environ.get("VERIFY_DATA_DIR", "data")).resolve(),
            tlc_jar=Path(os.environ.get("TLC_JAR", "tools/tla2tools.jar")).resolve(),
            java_bin=os.environ.get("JAVA_BIN", "java"),
            tlc_workers=os.environ.get("TLC_WORKERS", "auto"),
            apalache_jar=Path(
                os.environ.get("APALACHE_JAR", "tools/apalache/lib/apalache.jar")
            ).resolve(),
            tlapm_dir=Path(os.environ.get("TLAPM_DIR", "tools/tlapm-host")).resolve(),
            sandbox=os.environ.get("VERIFY_SANDBOX", "docker"),
            docker_bin=os.environ.get("DOCKER_BIN", "docker"),
            tlc_image=os.environ.get("VERIFY_TLC_IMAGE", "verify-tlc:latest"),
            apalache_image=os.environ.get("VERIFY_APALACHE_IMAGE", "verify-apalache:latest"),
            tlaps_image=os.environ.get("VERIFY_TLAPS_IMAGE", "verify-tlaps:latest"),
            sandbox_memory=os.environ.get("VERIFY_SANDBOX_MEMORY", "2g"),
            sandbox_cpus=os.environ.get("VERIFY_SANDBOX_CPUS", "2"),
            sandbox_pids_limit=int(os.environ.get("VERIFY_SANDBOX_PIDS_LIMIT", "256")),
            sandbox_scratch_size=os.environ.get("VERIFY_SANDBOX_SCRATCH_SIZE", "1g"),
            default_timeout_s=int(os.environ.get("VERIFY_DEFAULT_TIMEOUT_S", "300")),
            max_timeout_s=int(os.environ.get("VERIFY_MAX_TIMEOUT_S", "3600")),
            max_upload_bytes=int(os.environ.get("VERIFY_MAX_UPLOAD_BYTES", str(10 * 1024 * 1024))),
            max_concurrent_jobs=int(os.environ.get("VERIFY_MAX_CONCURRENT_JOBS", "2")),
            api_token=os.environ.get("VERIFY_API_TOKEN") or None,
        )
