"""HTTP API of the verification service.

Run it with:   uvicorn app.main:app --reload --reload-dir app
Then open:     http://localhost:8000/docs
"""

import logging
import re
import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    UploadFile,
)
from fastapi.responses import PlainTextResponse

from .config import Settings
from .executor import JobExecutor
from .models import ApalacheCommand, ApalacheOptions, Job, JobResult, JobStatus, TLAPSOptions, Tool
from .runners import build_runners
from .storage import JobStore
from .uploads import UploadError, resolve_spec, save_uploads

# A TLA+ operator name, e.g. "IndInv". Apalache options are passed on its command line,
# so only plain names are accepted.
OPERATOR_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
MAX_APALACHE_LENGTH = 1000
MAX_TLAPS_STRETCH = 100

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    store = JobStore(settings.data_dir)
    runners = build_runners(settings)
    executor = JobExecutor(store, runners, settings.max_concurrent_jobs)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for runner in runners.values():
            runner.sandbox.cleanup_orphans()
        # Jobs that were queued/running when the server stopped will never finish.
        for job in store.list():
            if not job.status.finished:
                job.status = JobStatus.error
                job.result = JobResult(summary="The server restarted before the job finished")
                store.save(job)
        yield

    app = FastAPI(
        title="Verification Service",
        description=(
            "Submit a formal verification job and get the result back. "
            "Tools for TLA+: TLC and Apalache check models, TLAPS checks proofs."
        ),
        version="0.3.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.store = store

    default_openapi = app.openapi

    def openapi() -> dict:
        if app.openapi_schema is None:
            _fix_swagger_upload_form(default_openapi())
        return app.openapi_schema

    app.openapi = openapi

    def check_api_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
        if settings.api_token and not (
            x_api_key and secrets.compare_digest(x_api_key, settings.api_token)
        ):
            raise HTTPException(401, "Missing or wrong X-API-Key header")

    def get_job_or_404(job_id: str) -> Job:
        job = store.get(job_id) if _valid_id(job_id) else None
        if job is None:
            raise HTTPException(404, "Job not found")
        return job

    @app.get("/health")
    def health() -> dict:
        return {
            "status": "ok",
            "sandbox": settings.sandbox,
            "tools": {tool.value: runner.available() for tool, runner in runners.items()},
        }

    @app.post("/jobs", status_code=202, dependencies=[Depends(check_api_key)])
    async def submit_job(
        background_tasks: BackgroundTasks,
        files: Annotated[
            list[UploadFile], File(description="The .tla and .cfg files, or one .zip of the spec folder")
        ],
        spec: Annotated[str | None, Form(description="Main module, e.g. Counter.tla")] = None,
        config: Annotated[str | None, Form(description="Model config, default <spec>.cfg")] = None,
        tool: Annotated[Tool, Form()] = Tool.tlc,
        timeout_s: Annotated[int | None, Form(gt=0, description="Time limit in seconds")] = None,
        command: Annotated[
            ApalacheCommand, Form(description="Apalache only: check, or typecheck to only check the types")
        ] = ApalacheCommand.check,
        init: Annotated[
            str | None, Form(description="Apalache only: operator that initializes the variables (default Init)")
        ] = None,
        next: Annotated[
            str | None, Form(description="Apalache only: transition operator (default Next)")
        ] = None,
        inv: Annotated[
            str | None, Form(description="Apalache only: invariants to check, e.g. Inv or InvA,InvB")
        ] = None,
        temporal: Annotated[
            str | None, Form(description="Apalache only: temporal properties to check, e.g. Liveness")
        ] = None,
        cinit: Annotated[
            str | None, Form(description="Apalache only: operator that initializes the CONSTANTS")
        ] = None,
        length: Annotated[
            int | None,
            Form(ge=0, le=MAX_APALACHE_LENGTH, description="Apalache only: maximal number of steps (default 10)"),
        ] = None,
        no_deadlock: Annotated[
            bool, Form(description="Apalache only: do not check for deadlocks")
        ] = False,
        stretch: Annotated[
            float | None,
            Form(
                gt=0,
                le=MAX_TLAPS_STRETCH,
                description="TLAPS only: multiply the provers' time limits by this factor, e.g. 5",
            ),
        ] = None,
    ) -> Job:
        runner = runners[tool]
        if not runner.available():
            if settings.sandbox == "docker":
                hint = "build the sandbox images with scripts/build_sandbox.sh"
            else:
                hint = f"download it with scripts/download_{tool.value}.sh" + (" host" if tool == Tool.tlaps else "")
            raise HTTPException(503, f"{tool.value} is not available on this server ({hint})")
        timeout_s = timeout_s or settings.default_timeout_s
        if timeout_s > settings.max_timeout_s:
            raise HTTPException(422, f"timeout_s may be at most {settings.max_timeout_s}")
        try:
            apalache = _apalache_options(tool, command, init, next, inv, temporal, cinit, length, no_deadlock)
            tlaps = _tlaps_options(tool, stretch, config or None)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

        job_id = uuid.uuid4().hex
        spec_dir = store.spec_dir(job_id)
        try:
            await save_uploads(files, spec_dir, settings.max_upload_bytes)
            spec, config = resolve_spec(
                spec_dir, spec, None if tool == Tool.tlaps else config, config_required=tool == Tool.tlc
            )
        except UploadError as exc:
            store.delete(job_id)
            raise HTTPException(400, str(exc)) from None

        job = Job(
            id=job_id,
            tool=tool,
            status=JobStatus.queued,
            spec=spec,
            config=config,
            apalache=apalache,
            tlaps=tlaps,
            timeout_s=timeout_s,
            created_at=datetime.now(timezone.utc),
        )
        store.save(job)
        background_tasks.add_task(executor.execute, job_id)
        return job

    @app.get("/jobs", dependencies=[Depends(check_api_key)])
    def list_jobs(limit: int = 50) -> list[Job]:
        return store.list()[:limit]

    @app.get("/jobs/{job_id}", dependencies=[Depends(check_api_key)])
    def get_job(job_id: str) -> Job:
        return get_job_or_404(job_id)

    @app.get(
        "/jobs/{job_id}/logs",
        response_class=PlainTextResponse,
        dependencies=[Depends(check_api_key)],
    )
    def get_logs(job_id: str) -> str:
        get_job_or_404(job_id)
        log_path = store.log_path(job_id)
        if not log_path.is_file():
            raise HTTPException(404, "No logs yet (the job has not started)")
        return log_path.read_text(errors="replace")

    @app.delete("/jobs/{job_id}", status_code=204, dependencies=[Depends(check_api_key)])
    def delete_job(job_id: str) -> None:
        job = get_job_or_404(job_id)
        if job.status == JobStatus.running:
            raise HTTPException(409, "Cannot delete a running job")
        store.delete(job_id)

    return app


def _fix_swagger_upload_form(schema: dict) -> None:
    """Make the POST /jobs form usable in Swagger UI (/docs).

    With OpenAPI 3.1, FastAPI describes a list of files in a way Swagger UI
    shows as text boxes instead of file pickers, and Swagger UI pre-fills
    optional fields with placeholder values ("string", 1) that it then sends.
    """
    form = schema["components"]["schemas"]["Body_submit_job_jobs_post"]["properties"]
    form["files"]["items"] = {"type": "string", "format": "binary"}
    for name in ("spec", "config", "timeout_s", "init", "next", "inv", "temporal", "cinit", "length", "stretch"):
        form[name]["examples"] = [""]


def _tlaps_options(tool: Tool, stretch: float | None, config: str | None) -> TLAPSOptions | None:
    """Check the TLAPS form fields. Raises ValueError with a message for the client."""
    if tool != Tool.tlaps:
        if stretch is not None:
            raise ValueError("These fields are only for tool=tlaps: stretch")
        return None
    if config:
        raise ValueError("TLAPS does not use a .cfg file: it checks the proofs in the spec itself")
    return TLAPSOptions(stretch=stretch)


def _apalache_options(
    tool: Tool,
    command: ApalacheCommand,
    init: str | None,
    next: str | None,
    inv: str | None,
    temporal: str | None,
    cinit: str | None,
    length: int | None,
    no_deadlock: bool,
) -> ApalacheOptions | None:
    """Check the Apalache form fields. Raises ValueError with a message for the client."""
    # Swagger UI sends empty strings for text fields left blank, and always sends the
    # default of `command` and `no_deadlock`: neither counts as using the field.
    given = {
        "command": command if command != ApalacheCommand.check else None,
        "init": init or None,
        "next": next or None,
        "inv": inv or None,
        "temporal": temporal or None,
        "cinit": cinit or None,
        "length": length,
        "no_deadlock": no_deadlock or None,
    }
    used = [name for name, value in given.items() if value is not None]
    if tool != Tool.apalache:
        if used:
            raise ValueError(f"These fields are only for tool=apalache: {', '.join(used)}")
        return None

    if command == ApalacheCommand.typecheck and (extra := [n for n in used if n != "command"]):
        raise ValueError(f"These fields can't be used with command=typecheck: {', '.join(extra)}")

    def operator(field: str) -> str | None:
        name = given[field]
        if name is not None and not OPERATOR_RE.fullmatch(name):
            raise ValueError(f"{field} must be an operator name such as Init, not {name!r}")
        return name

    def operators(field: str) -> list[str]:
        names = [n.strip() for n in (given[field] or "").split(",") if n.strip()]
        for name in names:
            if not OPERATOR_RE.fullmatch(name):
                raise ValueError(f"{field} must be operator names such as Inv or InvA,InvB, not {name!r}")
        return names

    return ApalacheOptions(
        command=command,
        init=operator("init"),
        next=operator("next"),
        inv=operators("inv"),
        temporal=operators("temporal"),
        cinit=operator("cinit"),
        length=length,
        no_deadlock=no_deadlock,
    )


def _valid_id(job_id: str) -> bool:
    # Job ids are uuid4 hex strings; anything else (e.g. "../") is rejected early.
    return len(job_id) == 32 and all(c in "0123456789abcdef" for c in job_id)


app = create_app()
