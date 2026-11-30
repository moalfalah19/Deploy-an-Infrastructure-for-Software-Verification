# Verification Service

A server where developers can send a formal verification job and get the result
back: pass/fail, a counterexample trace, and logs. It's like CI, but for formal
verification.

Three tools are supported, all for TLA+:

- **TLC**, the explicit-state model checker: it visits every reachable state.
- **Apalache**, the symbolic model checker: it translates the spec to logic formulas
  for the Z3 solver. It can check specs too large for TLC up to a number of steps,
  and prove inductive invariants (see [Apalache](#apalache)).
- **TLAPS**, the TLA+ proof system: it checks proofs written in the spec. A proof
  holds for all values of the constants, not just one model (see [TLAPS](#tlaps)).

Each tool is a "runner" behind the same interface, so Quint and Lean can be
added the same way.

## Quick start

Requirements: Python 3.11+ and Docker. Java is only needed if you run without the sandbox (11+ for TLC, 17+ for Apalache).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
./scripts/build_sandbox.sh           # downloads TLC, Apalache and TLAPS, builds the Docker images

uvicorn app.main:app --reload --reload-dir app
```

`--reload` restarts the server when you change the code; `--reload-dir app` makes it
watch only the `app/` folder, not the thousands of files in `.venv`.

Every job then runs in its own locked-down container (see [Sandbox](#sandbox)).
Without Docker, you can run jobs directly on your machine for development.
Don't do this on a shared server:

```bash
./scripts/download_tlc.sh
./scripts/download_apalache.sh       # optional, about 190 MB
./scripts/download_tlaps.sh host     # optional: Linux x86-64 or macOS on Apple Silicon only
VERIFY_SANDBOX=none uvicorn app.main:app --reload --reload-dir app
```

To build only one image: `./scripts/build_sandbox.sh tlc`, `... apalache` or `... tlaps`.
`GET /health` shows which tools are ready.

Open <http://localhost:8000/docs> for interactive API docs (Swagger UI). You can
upload files and try every endpoint from there.

Run the tests:

```bash
pytest
```

Tests that need Docker or a locally installed tool are skipped automatically if those aren't available.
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
      {"index": 2, "action": "Next", "location": "Counter.tla line 10, col 9 to line 10, col 24", "variables": {"x": 1}},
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
| `config` | no | Model config. TLC: default `<spec>.cfg`. Apalache: only used when you name it. TLAPS: not used |
| `tool` | no | `tlc` (default), `apalache` or `tlaps` |
| `timeout_s` | no | Time limit in seconds (default 300) |

Extra fields for `tool=apalache` (see [Apalache](#apalache)):

| Field | Description |
|---|---|
| `command` | `check` (default) or `typecheck` |
| `init` | Operator that initializes the variables (default `Init`) |
| `next` | Transition operator (default `Next`) |
| `inv` | Invariants to check, e.g. `Inv` or `InvA,InvB` |
| `temporal` | Temporal properties to check |
| `cinit` | Operator that initializes the `CONSTANTS` |
| `length` | Maximal number of steps (default 10, at most 1000) |
| `no_deadlock` | `true` to skip the deadlock check |

Extra field for `tool=tlaps` (see [TLAPS](#tlaps)):

| Field | Description |
|---|---|
| `stretch` | Multiply the provers' time limits by this factor, e.g. `5` (at most 100) |

### Job status

| Status | Meaning |
|---|---|
| `queued` | Waiting for a free slot |
| `running` | The tool is running |
| `passed` | No error found. For Apalache: none in executions up to `length` steps (see `result.summary`). For TLAPS: every proof obligation proved |
| `failed` | A property was violated: `result.trace` has the counterexample. For TLAPS: a proof step could not be proved, or has no proof (see `result.proof`) |
| `error` | Could not be checked, e.g. a parse error (see `result.details`) |
| `timeout` | Hit the time limit |

## Configuration

Set these with environment variables:

| Variable | Default | Description |
|---|---|---|
| `VERIFY_DATA_DIR` | `data` | Where job folders are stored |
| `VERIFY_SANDBOX` | `docker` | `docker`, or `none` to run tools directly (development only) |
| `VERIFY_TLC_IMAGE` | `verify-tlc:latest` | Docker image for TLC jobs |
| `VERIFY_APALACHE_IMAGE` | `verify-apalache:latest` | Docker image for Apalache jobs |
| `VERIFY_TLAPS_IMAGE` | `verify-tlaps:latest` | Docker image for TLAPS jobs |
| `VERIFY_SANDBOX_MEMORY` | `2g` | Memory limit per job (Java's heap gets half; the rest is for TLC's other memory or Apalache's Z3 solver) |
| `VERIFY_SANDBOX_CPUS` | `2` | CPU cores per job |
| `VERIFY_SANDBOX_PIDS_LIMIT` | `256` | Max processes/threads per job |
| `VERIFY_SANDBOX_SCRATCH_SIZE` | `1g` | Size of the in-memory scratch space for the tool's temporary files (counts toward the memory limit) |
| `DOCKER_BIN` | `docker` | Docker executable |
| `TLC_JAR` | `tools/tla2tools.jar` | Path to the TLA+ tools (only with `VERIFY_SANDBOX=none`) |
| `APALACHE_JAR` | `tools/apalache/lib/apalache.jar` | Path to Apalache (only with `VERIFY_SANDBOX=none`) |
| `TLAPM_DIR` | `tools/tlapm-host` | TLAPS folder from `download_tlaps.sh host` (only with `VERIFY_SANDBOX=none`) |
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
  models.py        request/response models (Job, JobResult, TraceState, ProofResult)
  uploads.py       safe saving of uploaded files and zips
  storage.py       job folders on disk (data/jobs/<id>/)
  executor.py      runs jobs in the background, limits concurrency
  sandbox.py       where tools run: DockerSandbox (default) or NoSandbox
  runners/
    base.py        the interface every tool runner implements
    tlc.py         builds the TLC command and parses its output into a JobResult
    apalache.py    the same for Apalache; reads counterexamples in ITF format
    tlaps.py       the same for TLAPS; reads tlapm's per-obligation messages
sandbox/tlc/       Dockerfile for the TLC sandbox image
sandbox/apalache/  Dockerfile for the Apalache sandbox image
sandbox/tlaps/     Dockerfile for the TLAPS sandbox image
scripts/           download_tlc.sh (TLC + module libraries), download_apalache.sh,
                   download_tlaps.sh, build_sandbox.sh
                   prove_inductive_invariant.py: submits the three jobs of an inductive proof
benchmarks/        run_tlaplus_examples.py: runs the official TLA+ examples through the service
                   results-tlaplus-examples.json: TLC models (149/152)
                   results-tlaplus-examples-symbolic.json: Apalache models (46/46)
                   results-tlaplus-examples-proofs.json: TLAPS proofs
examples/          small specs: passing, invariant bug, deadlock, parse error, inductive
                   invariant (with a TLAPS proof of the same property)
tests/
  test_api.py      end-to-end tests, run once without a sandbox and once in Docker
  test_apalache.py Apalache jobs, options and output parsing
  test_tlaps.py    TLAPS jobs, options and output parsing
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

Apalache jobs go the same way. Step 2 runs `java -jar apalache.jar check --inv=... Spec.tla`
in the Apalache image, and step 3 uses Apalache's exit codes (0 = no error, 12 =
violation, 120 = type error, 255 = parse or configuration error) and its ITF trace file.
The result has the same shape for both tools.

TLAPS jobs run `tlapm --strict --toolbox 0 0 Spec.tla` in the TLAPS image. The
`--toolbox` option makes tlapm print a machine-readable message for every proof
obligation (where it is, which prover tried it, proved or failed and why), which
`result.proof` is built from. Exit codes: 0 = all proved, 10 = some obligations
failed, 11 = proof steps without a proof, 3 = parse error or unknown module.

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
| TLC simulation (`-simulate`) and `-generate` mode | No way to pass TLC options yet | 5 models |
| Experimental TLC features (e.g. action composition, `-Dtlc2.tool.impl.Tool.cdot=true`) | No way to pass Java options | 2 models |
| Data files next to the spec (e.g. `.ndjson` traces for trace validation) | Only `.tla` and `.cfg` files are uploaded | 1 model |
| Untranslated PlusCal | The service doesn't run the PlusCal translator. Translate first (Toolbox or VS Code), so the TLA+ translation is in the file | — |
| Modules in subfolders | TLC only looks next to the main spec. Put all modules in one folder | — |
| Very large models | Each job is limited to 2 GB memory, 2 CPUs and at most 1 hour (configurable) | — |

To turn off deadlock checking (what the Toolbox checkbox does), put
`CHECK_DEADLOCK FALSE` in your `.cfg` file.

To run the benchmark yourself:

```bash
git clone --depth 1 https://github.com/tlaplus/Examples.git ../tlaplus-examples
uvicorn app.main:app &
python benchmarks/run_tlaplus_examples.py ../tlaplus-examples --max-runtime 60
```

## Apalache

[Apalache](https://apalache-mc.org) checks the same TLA+ specs as TLC, in a different way.
TLC visits every reachable state one by one. Apalache translates the spec and a number
of steps into logic formulas and asks the Z3 solver whether a property can be broken.

| | TLC | Apalache |
|---|---|---|
| Method | Visits every reachable state | Solves formulas for executions up to `length` steps |
| "Passed" means | No error in **any** reachable state of the model | No error in executions of up to `length` steps |
| Needs in the spec | Nothing extra | A type annotation for every variable and constant |
| Options come from | The `.cfg` file | Form fields (`init`, `inv`, `length`, ...), or a `.cfg` you name |
| Infinite or huge state spaces | Can't finish | Fine, as long as each step is small enough for the solver |
| Counterexample | States with action names | States only |

Type annotations are comments, so TLC ignores them. The examples in `examples/` have
them and work with both tools:

```tla
VARIABLE
    \* @type: Int;
    x
```

Check the buggy counter with Apalache, using the invariant from its `.cfg`:

```bash
curl -F files=@examples/counter-bug/Counter.tla -F files=@examples/counter-bug/Counter.cfg \
     -F tool=apalache -F config=Counter.cfg http://localhost:8000/jobs
# -> "failed", "Invariant TypeOK is violated after 5 steps", trace x = 0..5
```

Or without a `.cfg`, with options:

```bash
curl -F files=@examples/counter-bug/Counter.tla -F tool=apalache -F inv=TypeOK http://localhost:8000/jobs
```

**Bounded checking.** Add `-F length=3` to the last command and the job **passes**,
with the summary "No error found in executions of up to 3 steps": the bug needs 5
steps. A pass from Apalache always says how far it looked.

Only type-check a spec: `-F tool=apalache -F command=typecheck`.

### Inductive invariants

An inductive invariant proves a property for executions of **any** length, without
visiting the states. Bounded checking can't do that, and TLC can only do it when the
state space is small enough to enumerate. Like a TLC model, the proof is for fixed
constants (for example 4 nodes), not for every system size. `IndInv` is inductive if
it holds at the start and every step keeps it. The proof is three jobs:

| Step | Meaning | Options |
|---|---|---|
| 1 | `Init => IndInv` | `init=Init inv=IndInv length=0` |
| 2 | `IndInv /\ Next => IndInv'` | `init=IndInv inv=IndInv length=1` |
| 3 | `IndInv => Safe` | `init=IndInv inv=Safe length=0` |

`examples/inductive-invariant/Even.tla` is a counter that grows forever in steps of 2,
so TLC can never finish it. This proves that it never becomes 7:

```bash
python scripts/prove_inductive_invariant.py examples/inductive-invariant --spec Even --ind-inv IndInv --safe Safe
```

```
passed     1. Init => IndInv              4 s   No error found in executions of up to 0 steps.
passed     2. IndInv /\ Next => IndInv'   4 s   No error found in executions of up to 1 step.
passed     3. IndInv => Safe              3 s   No error found in executions of up to 0 steps.

Proved: Safe holds in every reachable state, for executions of any length.
```

`--spec Even` names the main module, because the folder also has the TLAPS proofs
(see [TLAPS](#tlaps)). With `--ind-inv NotSeven` step 2 fails with the counterexample `x = 5`, then `x = 7`:
"x is not 7" is true in every reachable state, but it is not inductive.

The script only submits three ordinary jobs and combines the results. The service
itself has no notion yet of a proof made of several jobs.

### Tested on real specs

**Official examples.** `benchmarks/run_tlaplus_examples.py --mode symbolic` runs the
Apalache models of [tlaplus/Examples](https://github.com/tlaplus/Examples) the way that
repository's own CI does (`check --length=5` with the model's `.cfg`). **All 46 gave
the expected result**: 45 that should pass and 1 safety violation. The median job took
6 s. One model timed out in the first run, while the machine was busy with other jobs,
and passed when rerun with a longer time limit.

**An inductive proof from research.** The
[BEEFY protocol specification](https://github.com/relab/formal-modeling-beefy-artifacts)
(a finality-proof protocol for Polkadot light clients, about 900 lines of TLA+ for this
part) comes with an inductive invariant of 16 clauses for Apalache. All three steps pass
through the service, each job in the default sandbox (2 CPUs, 2 GB):

| Job | Result | Time |
|---|---|---|
| `typecheck` | passed | 5 s |
| 1. `Init => IndInv` | passed | 10 s |
| 2. `IndInv /\ Next => IndInv'` | passed | about 20 min |
| 3. `IndInv => Safe` | passed | 66 s |

Step 2 used about 720 MB when run outside the sandbox. It ran while other jobs used
the same machine, so its time is only a rough figure.

```bash
python scripts/prove_inductive_invariant.py path/to/InductiveInvariant \
    --spec Apa_Beefy_inductive --ind-init IndInit --ind-inv IndInv --safe Safe --timeout 3600
```

The same repository's TLC models also give their documented results through the
service: safety passes (668,875 states, 40 s), liveness passes (14 min, with a 4 GB
limit), and the single-round variant fails with a liveness counterexample.

### Apalache limits

- **Apalache's own restrictions.** Specs need type annotations, and some TLA+ is not
  supported (for example recursive functions over unbounded sets). See the
  [Apalache manual](https://apalache-mc.org/docs/).
- **No Community Modules or TLAPS library** in the Apalache image; Apalache has its
  own standard modules (`Apalache`, `Variants`, ...).
- **Only these options**: `init`, `next`, `inv`, `temporal`, `cinit`, `length`,
  `no_deadlock`. Other Apalache options (`--tuning-options`, `--max-error`, the
  `simulate` command) can't be set. Arbitrary command-line options are refused on purpose.
- **Violated property name.** Apalache reports "state invariant N violated". The
  result names the property only when the job checks exactly one.
- **Memory.** Java gets half of the job's memory limit and Z3 the rest. Large
  inductive steps may need a higher `VERIFY_SANDBOX_MEMORY`.

## TLAPS

[TLAPS](https://proofs.tlapl.us), the TLA+ Proof System, checks **proofs** written in
the spec. The proof manager `tlapm` splits each proof into small claims called
*obligations* and hands each one to automatic provers (SMT with Z3, Zenon, Isabelle,
and LS4 for temporal logic) until one of them proves it.

| | TLC | Apalache | TLAPS |
|---|---|---|---|
| Checks | Every state of a model | Executions up to `length` steps | A proof written in the spec |
| Holds for | Fixed constants (e.g. 3 nodes) | Fixed constants, up to `length` steps | **All** values of the constants, executions of any length |
| You write | Spec + `.cfg` | Spec + type annotations | Spec + the whole proof |
| On failure | Counterexample | Counterexample | The proof steps that could not be proved |

`examples/inductive-invariant/` shows the difference on one spec: `Even.tla` is a
counter that grows forever, so TLC can't finish it. Apalache proves "x is never 7"
with three jobs (above), and `EvenProof.tla` proves the same property with TLAPS:

```bash
curl -F files=@examples/inductive-invariant/Even.tla -F files=@examples/inductive-invariant/EvenProof.tla \
     -F tool=tlaps -F spec=EvenProof http://localhost:8000/jobs
# -> "passed", "All 8 proof obligations proved."
```

`EvenProofWrong.tla` tries to prove that "x is not 7" is inductive on its own, which
is false (5 → 7). TLAPS can't prove that step:

```json
"status": "failed",
"result": {
  "summary": "1 of 6 proof obligations could not be proved.",
  "violation": "proof",
  "proof": {
    "obligations": 6, "proved": 5, "failed": 1,
    "failed_obligations": [{
      "location": "EvenProofWrong.tla line 13, col 3 to line 13, col 5",
      "obligation": "ASSUME NEW VARIABLE x\nPROVE  x \\in Int /\\ x # 7 /\\ [x' = x + 2]_(x) => (x \\in Int /\\ x # 7)'",
      "attempts": [{"prover": "smt", "reason": "timeout"}, {"prover": "zenon", "reason": "false"},
                   {"prover": "isabelle", "reason": "false"}]
    }]
  }
}
```

`reason` is `false` when a prover could not find a proof, and `timeout` when it ran
out of time. `stretch` multiplies the provers' time limits; the official examples use 5.

**Incomplete proofs fail.** The service always runs `tlapm --strict`. Without it,
tlapm reports "All obligations proved" and exits with 0 even when some proof steps
have no proof at all (left out, or marked `OMITTED`). With it, the job fails with
`violation: "incomplete"` and `result.proof.incomplete_steps` lists them.

A TLAPS job does not use a `.cfg` file. Upload all modules the proof uses; the TLAPS
library (`TLAPS`, `NaturalsInduction`, `FiniteSetTheorems`, ...) and the Community
Modules are included.

### Tested on real proofs

**Official examples.** `benchmarks/run_tlaplus_examples.py --mode proofs` checks the
TLAPS proofs in [tlaplus/Examples](https://github.com/tlaplus/Examples) the way that
repository's own CI does (`--stretch 5`, proofs that take at most 5 minutes there).
**All 66 gave the expected result**:

- 63 proofs passed, with 7,975 proof obligations between them. The largest were
  `VoteProof` (809 obligations, 72 s), `bcastByz` (807, 101 s) and the Lamport mutex
  proof `LamportMutex_proofs` (750, 78 s).
- 3 proofs failed as **incomplete**, as expected: they leave steps open on purpose
  (`Paxos/Voting`, `PaxosHowToWinATuringAward/Voting`, `byzpaxos/PConProof`). The
  examples' CI checks these three without `--strict` for that reason.
- 3 more are skipped, as in the examples' CI: they fail on Linux or need TLAPS
  features that aren't implemented yet.

The median job took 1 s and the longest 101 s, each in the sandbox with 2 CPUs and
2 GB, on an x86-64 machine (no emulation).

### TLAPS limits

- **x86-64 only.** TLAPS is only built for Linux on x86-64 (and macOS on Apple
  Silicon, which Docker can't use). The image is x86-64, so on an Apple Silicon Mac
  Docker runs it through emulation, which is slower. The build also needs glibc 2.42
  or newer, so the image is based on Ubuntu 26.04.
- **A moving version.** TLAPS publishes a rolling pre-release: `1.6.0-pre` is rebuilt
  from the newest code. `tools/tlapm/VERSION.txt` records which build was downloaded
  (its checksum and date), and `TLAPM_SHA256` can pin one build.
- **No reuse between jobs.** tlapm keeps a cache of proved obligations, so re-checking
  an unchanged step is instant. The service keeps it in the job's scratch space,
  which is deleted after the job. Keeping it between jobs would be much faster, but a
  cache is a list of "already proved" results: a cache shared between users would let
  one user make another user's unproved steps look proved. It would have to be kept
  per user or per project.
- **Only `stretch`.** Other tlapm options (checking one theorem with `--line`,
  Isabelle proof reconstruction with `-C`, choosing provers) can't be set.
- **Proofs are only checked in the main module.** Modules it `EXTENDS` are loaded
  for their definitions; submit each module with proofs as its own job.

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

Apalache jobs run in the same sandbox with one difference: `/scratch` allows
loading native libraries (Docker mounts it `noexec` by default), because Apalache
unpacks its Z3 solver library there. Jobs can already run programs in their own
container (`IOExec`), so this doesn't give them anything new.

TLAPS jobs run with the same restrictions as TLC jobs (`/scratch` stays `noexec`).
The only difference is `--platform linux/amd64`, because TLAPS only exists for
x86-64 Linux.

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
- **More tools.** Add a `QuintRunner` (or Lean) in `app/runners/` and register it in
  `runners/__init__.py`, the way `ApalacheRunner` and `TLAPSRunner` were added.
- **Reusing TLAPS results.** Keeping tlapm's cache between jobs would make re-checking
  a changed proof much faster (see [TLAPS limits](#tlaps-limits)).
- **Jobs with several steps.** An inductive proof is three jobs that belong together.
  Today a client script combines them; the service could track them as one job.
- **TLC options.** Let jobs choose simulation mode and other safe TLC options.
