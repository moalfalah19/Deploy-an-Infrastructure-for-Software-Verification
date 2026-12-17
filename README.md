# Deploy-an-Infrastructure-for-Software-Verification

# Deploy an Infrastructure for Software Verification

DAT620 – Project in Computer Science  
University of Stavanger, Autumn 2026

## About the project

This project investigates how formal verification tasks can be
executed on a remote server instead of a developer's local machine.

We developed a verification service using FastAPI and Docker.
Users can submit TLA+ specifications through a REST API, monitor
their jobs and retrieve verification results, logs and
counterexamples.

## Supported tools

- TLC – Explicit-state model checking. "Is there any state in this model where something goes wrong?"
- Apalache – Symbolic model checking. "Can something go wrong within N steps?"
- TLAPS – Proof verification. "Is this true for all executions and all values of the constants?"

## Repository structure

| Directory | Description |
|-----------|-------------|
| verification-service | Final implementation |
| prototypes | Earlier implementations developed during the project |
| experiments | Initial experiments with TLC and Isabelle |
| tlaplus-examples | External specifications used for benchmarking |
| docs | Project documentation |


## Getting started

How a job runs:

1. The developer uploads the `.tla` (and `.cfg`) files to the REST API (`POST /jobs`).
2. The API saves them and answers at once with a job ID.
3. In the background, the job runs in its own Docker container: no network, a
   read-only filesystem, a non-root user, and limits on memory, CPU and processes.
   Uploaded specs are untrusted: TLA+ can read and write files and even run commands.
4. The developer fetches the result with `GET /jobs/{id}`.

Requirements:

- Python 3.11 or newer
- Docker (on a Mac: Docker Desktop)
- Git

TLAPS is only built for x86-64 Linux. On an Apple Silicon Mac, Docker runs it
through emulation, which works but is slower.

## How to run it

**1. Get the code**

```bash
git clone https://github.com/moalfalah19/Deploy-an-Infrastructure-for-Software-Verification.git
cd Deploy-an-Infrastructure-for-Software-Verification/verification-service
```

**2. Install the Python packages**

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

**3. Build the sandboxes.** Start Docker first. This downloads TLC, Apalache and
TLAPS and builds one Docker image per tool. It takes a few minutes the first time.

```bash
./scripts/build_sandbox.sh
```

**4. Start the server**

```bash
uvicorn app.main:app --reload --reload-dir app
```

The service is now running. You can use it in two ways:

- **In the browser:** open <http://localhost:8000/docs>. This page lists every endpoint
  and lets you try them:
  1. **GET /health** → **Try it out** → **Execute** shows which tools are ready.
  2. **POST /jobs** → **Try it out**. Under `files`, click **Add string item** once per
     file and choose the files. Fill in `tool` and the other fields you need (as in the
     terminal examples in step 6), and click **Execute**. Copy the `id` from the answer.
  3. **GET /jobs/{job_id}** → **Try it out**, paste the `id` and click **Execute** to see
     the result. **GET /jobs/{job_id}/logs** shows the tool's full output.
- **In the terminal** with `curl`, as shown in steps 5–7.

**5. Check that all tools are ready** (in a new terminal window):

```bash
curl http://localhost:8000/health
# {"status":"ok","sandbox":"docker","tools":{"tlc":true,"apalache":true,"tlaps":true}}
```

**6. Submit a job.** From `verification-service`, one example per tool:

```bash
# TLC: a counter with a bug -> "failed", "Invariant TypeOK is violated"
curl -F files=@examples/counter-bug/Counter.tla -F files=@examples/counter-bug/Counter.cfg \
     http://localhost:8000/jobs

# Apalache: the same bug -> "failed", "Invariant TypeOK is violated after 5 steps"
curl -F files=@examples/counter-bug/Counter.tla -F tool=apalache -F inv=TypeOK \
     http://localhost:8000/jobs

# TLAPS: a proof that the counter in Even.tla never becomes 7 -> "passed"
curl -F files=@examples/inductive-invariant/Even.tla -F files=@examples/inductive-invariant/EvenProof.tla \
     -F tool=tlaps -F spec=EvenProof http://localhost:8000/jobs
```

Each answer contains an `id`.

**7. Get the result**

```bash
curl http://localhost:8000/jobs/<id>         # status and result
curl http://localhost:8000/jobs/<id>/logs    # the tool's full output
```
| Status | Meaning |
|---|---|
| `queued`, `running` | Not finished yet: ask again in a moment |
| `passed` | No error found (Apalache: within the number of steps checked; TLAPS: every proof step proved) |
| `failed` | A property was violated (`result.trace` has the counterexample), or a proof step could not be proved (`result.proof`) |
| `error` | The spec could not be checked, e.g. a syntax error (`result.details`) |
| `timeout` | The job hit its time limit (default 300 s; send `-F timeout_s=...` for more) |




## Authors

- Ahmad Mohammad Debsouzeit
- Mohanad Nafi Al-Falah

## Supervisors

- Nejm Saadallah
- Daniel Osmundsen Dirdal
