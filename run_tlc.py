import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path

parser = argparse.ArgumentParser(description="Run a local TLC verification job.")
parser.add_argument("spec")
parser.add_argument("config")
parser.add_argument("--timeout", type=float, default=60)
args = parser.parse_args()

if not 0 < args.timeout < float("inf"):
    parser.error("--timeout must be a positive, finite number")

spec = Path(args.spec).resolve()
config = Path(args.config).resolve()
jar = Path.home() / "Downloads/TLA+ Toolbox.app/Contents/Eclipse/tla2tools.jar"

for path in (spec, config, jar):
    if not path.is_file():
        parser.error("File not found: {}".format(path))

results = Path("results").resolve()
results.mkdir(exist_ok=True)
run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=str(results)))

command = [
    "java",
    "-XX:+UseParallelGC",
    "-cp", str(jar),
    "tlc2.TLC",
    "-metadir", str(run_dir / "states"),
    "-config", str(config),
    str(spec),
]

exit_code = None
error = None
started = time.monotonic()

with (run_dir / "tlc.log").open("w") as log:
    try:
        process = subprocess.run(
            command,
            cwd=str(spec.parent),
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=args.timeout,
        )
        exit_code = process.returncode

        if exit_code == 0:
            outcome = "passed"
        elif exit_code == 12:
            outcome = "invariant_violation"
        else:
            outcome = "error"

    except subprocess.TimeoutExpired:
        outcome = "timeout"

    except OSError as exc:
        outcome = "launch_error"
        error = str(exc)

result = {
    "spec": str(spec),
    "config": str(config),
    "outcome": outcome,
    "tlc_exit_code": exit_code,
    "duration_seconds": round(time.monotonic() - started, 3),
    "timeout_seconds": args.timeout,
    "error": error,
}

with (run_dir / "result.json").open("w") as output:
    json.dump(result, output, indent=2)
    output.write("\n")

print(json.dumps(result, indent=2))
print("Results saved in:", run_dir)

# The runner's exit status is separate from TLC's recorded exit code.
raise SystemExit(0 if outcome == "passed" else 1)