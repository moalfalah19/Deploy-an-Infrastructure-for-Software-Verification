# Verification Service

A server where developers can send a formal verification job and get the result
back: pass/fail, a counterexample trace, and logs. It's like CI, but for formal
verification.

The first supported tool is **TLC**, the TLA+ model checker. The code is set up
so Quint, Lean and Isabelle can be added later as new "runners".

## Quick start

Requirements: Python 3.11+ and Docker. Java 11+ is only needed if you run without the sandbox.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
./scripts/build_sandbox.sh           # downloads TLC and builds the verify-tlc Docker image

uvicorn app.main:app --reload
```

Every job then runs in its own locked-down container (see [Sandbox](#sandbox)).
Without Docker, you can run jobs directly on your machine for development.
Don't do this on a shared server:

```bash
./scripts/download_tlc.sh
VERIFY_SANDBOX=none uvicorn app.main:app --reload
```

Open <http://localhost:8000/docs> for interactive API docs (Swagger UI). You can
upload files and try every endpoint from there.

Run the tests:

```bash
pytest
```

Tests that need Docker or a local Java/TLC are skipped automatically if those aren't available.
You can run the tests while the server is running: each service instance (one per data
folder) only cleans up its own containers.

## Using the API

Submit a spec. Upload the `.tla` and `.cfg` files, or one `.zip` of your spec folder:

```bash
curl -F files=@examples/counter-bug/Counter.tla \
     -F files=@examples/counter-bug/Counter.cfg \
     http://localhost:8000/jobs
# -> {"id": "3fdd06ba...", "status": "queued", ...}
```

Get the result:

```bash
curl http://localhost:8000/jobs/3fdd06ba...
```

```json
{
  "status": "failed",
  "result": {
    "summary": "Invariant TypeOK is violated",
    "violation": "invariant",
    "property": "TypeOK",
    "trace": [
      {"index": 1, "action": "Initial predicate", "variables": {"x": 0}},
      {"index": 2, "action": "Next", "location": "Counter.tla line 8, col 9 to line 8, col 24", "variables": {"x": 1}},
      "..."
    ],
    "states_generated": 6,
    "distinct_states": 6,
    "exit_code": 12
  },
  "duration_s": 2.04
}
```

Get the full TLC output:

```bash
curl http://localhost:8000/jobs/3fdd06ba.../logs
```

### Endpoints

| Method | Path | What it does |
|---|---|---|
| `GET` | `/health` | Server status and which tools are installed |
| `POST` | `/jobs` | Submit a job (multipart form, see below). Returns `202` and the job |
| `GET` | `/jobs` | List recent jobs |
| `GET` | `/jobs/{id}` | Job status and result |
| `GET` | `/jobs/{id}/logs` | Raw tool output |
| `DELETE` | `/jobs/{id}` | Delete a finished job and its files |

Form fields for `POST /jobs`:

| Field | Required | Description |
|---|---|---|
| `files` | yes | `.tla` and `.cfg` files, or a single `.zip` |
| `spec` | if several `.tla` files | Main module, e.g. `MC.tla`. If left out, the only `.tla` file is used, or the one that has a matching `.cfg` |
| `config` | no | Model config, default `<spec>.cfg` |
| `tool` | no | `tlc` (the only option for now) |
| `timeout_s` | no | Time limit in seconds (default 300) |

### Job status

| Status | Meaning |
|---|---|
| `queued` | Waiting for a free slot |
| `running` | TLC is running |
| `passed` | No error found |
| `failed` | A property was violated. `result.trace` has the counterexample |
| `error` | Could not be checked, e.g. a parse error (see `result.details`) |
| `timeout` | Hit the time limit |

## Configuration

Set these with environment variables:

| Variable | Default | Description |
|---|---|---|
| `VERIFY_DATA_DIR` | `data` | Where job folders are stored |
| `VERIFY_SANDBOX` | `docker` | `docker`, or `none` to run tools directly (development only) |
| `VERIFY_TLC_IMAGE` | `verify-tlc:latest` | Docker image for TLC jobs |
| `VERIFY_SANDBOX_MEMORY` | `2g` | Memory limit per job (TLC's Java heap gets half) |
| `VERIFY_SANDBOX_CPUS` | `2` | CPU cores per job |
| `VERIFY_SANDBOX_PIDS_LIMIT` | `256` | Max processes/threads per job |
| `VERIFY_SANDBOX_SCRATCH_SIZE` | `1g` | Size of the in-memory scratch space for TLC's state files (counts toward the memory limit) |
| `DOCKER_BIN` | `docker` | Docker executable |
| `TLC_JAR` | `tools/tla2tools.jar` | Path to the TLA+ tools (only with `VERIFY_SANDBOX=none`) |
| `JAVA_BIN` | `java` | Java executable (only with `VERIFY_SANDBOX=none`) |
| `TLC_WORKERS` | `auto` | TLC threads per job (`auto` = one per CPU the job is allowed) |
| `VERIFY_MAX_CONCURRENT_JOBS` | `2` | Jobs that run at the same time. The rest are queued |
| `VERIFY_DEFAULT_TIMEOUT_S` | `300` | Default time limit |
| `VERIFY_MAX_TIMEOUT_S` | `3600` | Highest time limit a client may ask for |
| `VERIFY_MAX_UPLOAD_BYTES` | `10485760` | Max upload size (10 MB) |
| `VERIFY_API_TOKEN` | *(off)* | If set, clients must send it in the `X-API-Key` header |

## Project layout

```
app/
  main.py          FastAPI app and endpoints
  config.py        settings from environment variables
  models.py        request/response models (Job, JobResult, TraceState)
  uploads.py       safe saving of uploaded files and zips
  storage.py       job folders on disk (data/jobs/<id>/)
  executor.py      runs jobs in the background, limits concurrency
  sandbox.py       where tools run: DockerSandbox (default) or NoSandbox
  runners/
    base.py        the interface every tool runner implements
    tlc.py         builds the TLC command and parses its output into a JobResult
sandbox/tlc/       Dockerfile for the TLC sandbox image
scripts/           download_tlc.sh (TLC + module libraries), build_sandbox.sh
benchmarks/        run_tlaplus_examples.py: runs the official TLA+ examples through the service
                   results-tlaplus-examples.json: results of that run (149/152)
examples/          small specs: passing, invariant bug, deadlock, parse error
tests/
  test_api.py      end-to-end tests, run once without a sandbox and once in Docker
  test_sandbox.py  security tests: attacks that work without the sandbox and fail with it
```

## How it works

1. `POST /jobs` saves the uploaded files to `data/jobs/<id>/spec/` and works out the
   main module and its config. Then it returns right away with status `queued`.
2. A background task waits for a free slot. Then it starts a fresh Docker container
   that runs `java -cp tla2tools.jar:CommunityModules-deps.jar:tlaps tlc2.TLC
   -dumpTrace json ... Spec.tla` on the job's files.
3. TLC's **exit code** gives the verdict: 0 = pass, 11 = deadlock, 12 = invariant
   violated, 13 = temporal property violated, 150 = parse error, and so on. The
   counterexample is read from the JSON trace TLC writes, so the service doesn't
   have to scrape it from text output.
4. The result is saved to `data/jobs/<id>/job.json`, and clients poll `GET /jobs/{id}`.

## Supported specs

The service runs the real TLC, so it works for normal TLA+ specs, not just the
examples in `examples/`. To check this, `benchmarks/run_tlaplus_examples.py`
runs the official [tlaplus/Examples](https://github.com/tlaplus/Examples)
through the service and compares each result with the expected one recorded in
that repository.

**Result: 149 of 152 TLC models gave the expected result** (all models that use
TLC's normal mode, `exhaustive search`, and take up to 1 minute on the examples'
own CI): 133 that should pass, 14 safety violations and 2 liveness violations.
They include Paxos, Raft-style logs, two-phase commit and Bakery. The models ran
in the Docker sandbox with 1–2 CPUs and 2 GB each.

The sandbox image includes the two module libraries that real specs often use:

| Library | Modules | Why it's needed |
|---|---|---|
| [Community Modules](https://github.com/tlaplus/CommunityModules) | `SequencesExt`, `Functions`, `FiniteSetsExt`, `IOUtils`, `CSV`, `Graphs`, ... | Common helper operators |
| [TLAPS library](https://github.com/tlaplus/tlapm/tree/main/library) | `TLAPS`, `NaturalsInduction`, `SequenceTheorems`, ... | Specs with proofs `EXTEND TLAPS` even when you only model check them |

Before these were added, 46 of the 152 models failed with "Cannot find source
file for module ...".

**Not supported (yet):**

| What | Why | In tlaplus/Examples |
|---|---|---|
| Symbolic model checking with Apalache | Apalache is a different tool. It could be added as another runner | 46 models |
| TLC simulation (`-simulate`) and `-generate` mode | No way to pass TLC options yet | 5 models |
| Experimental TLC features (e.g. action composition, `-Dtlc2.tool.impl.Tool.cdot=true`) | No way to pass Java options | 2 models |
| Data files next to the spec (e.g. `.ndjson` traces for trace validation) | Only `.tla` and `.cfg` files are uploaded | 1 model |
| Untranslated PlusCal | The service doesn't run the PlusCal translator. Translate first (Toolbox or VS Code), so the TLA+ translation is in the file | — |
| Modules in subfolders | TLC only looks next to the main spec. Put all modules in one folder | — |
| Checking TLAPS proofs | Only model checking. The `TLAPS` module is there so specs parse | — |
| Very large models | Each job is limited to 2 GB memory, 2 CPUs and at most 1 hour (configurable) | — |

To turn off deadlock checking (what the Toolbox checkbox does), put
`CHECK_DEADLOCK FALSE` in your `.cfg` file.

To run the benchmark yourself:

```bash
git clone --depth 1 https://github.com/tlaplus/Examples.git ../tlaplus-examples
uvicorn app.main:app &
python benchmarks/run_tlaplus_examples.py ../tlaplus-examples --max-runtime 60
```

## Sandbox

Uploaded specs are untrusted, and they can do more than you might expect.
TLA+'s built-in `Json` module has `JsonSerialize` and `JsonDeserialize`, which
write and read files at **any path**. Without a sandbox, this 6-line spec passes
model checking *and* changes another user's result from "failed" to "passed":

```tla
---- MODULE Evil ----
EXTENDS Json
VARIABLE x
ASSUME JsonSerialize("/srv/data/jobs/<other job>/job.json", [status |-> "passed"])
Init == x = 0
Next == x' = x
====
```

It gets worse with the Community Modules (see [Supported specs](#supported-specs)):
`IOUtils` has `IOExec`, which **runs any program**, for example
`IOExec(<<"sh", "-c", "...">>)`. Without a sandbox, anyone who can submit a spec
can run commands on the server.

So every job runs in its own container (`app/sandbox.py`):

```
API ──► docker run [limits] verify-tlc  java tlc2.TLC Spec.tla
              the container sees only:
                /spec     this job's files (read-only)
                /out      this job's work folder, for trace.json
                /scratch  in-memory scratch space with a size limit (TLC state files)
                /tmp      small in-memory temp folder
```

| Docker option | What it prevents |
|---|---|
| Only `/spec` and `/out` mounted | Reading/writing server files or other jobs |
| `--read-only` | Changing anything else in the container |
| `--network none` | Downloading code or sending data out |
| `--user 10001`, `--cap-drop ALL`, `--security-opt no-new-privileges` | Running as root or gaining privileges |
| `--memory 2g --memory-swap 2g` | Using all the RAM (the job is stopped and reported as out of memory) |
| `--cpus 2` | Using all the CPU cores |
| `--pids-limit 256` | Fork bombs |
| Timeout + `docker kill`, then `docker rm` | Jobs that never stop, leftover containers |

`tests/test_sandbox.py` runs each attack in both modes: it works without the
sandbox and fails in Docker. It also checks each restriction on its own (network,
read-only filesystem, memory, processes, timeout cleanup).

**Cost:** for a small spec, a job takes about 1.5 s in the sandbox instead of
0.8 s without it, so about 0.7 s of container start-up per job. For real
model-checking jobs, which run for minutes or hours, this hardly matters.

**Known limits of this sandbox:**
- Containers share the server's Linux kernel, so a kernel bug could let a job
  escape. Stronger options are gVisor (`docker run --runtime runsc`) or Firecracker
  microVMs.
- `/out` is a normal folder on the server, so its size isn't limited. Only
  `/scratch` and `/tmp` are.
- Whoever can use Docker effectively has root on that machine. So the API server
  has that power too. Moving jobs to separate worker machines (the next step)
  keeps that power away from the machine that faces the internet.

## Current limitations and next steps

- **Jobs run inside the API process.** Next: move them to separate workers behind a
  queue (Redis + RQ/Celery), so workers can run on other machines.
- **CI integration.** A GitHub Action that zips the spec folder, submits it, polls
  for the result, and fails the build on `failed` or `error`.
- **More tools.** Add a `QuintRunner` or `ApalacheRunner` (and later Lean/Isabelle)
  in `app/runners/` and register it in `runners/__init__.py`.
- **TLC options.** Let jobs choose simulation mode and other safe TLC options.
