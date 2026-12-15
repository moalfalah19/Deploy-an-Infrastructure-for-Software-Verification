"""Run the official TLA+ examples through the verification service.

https://github.com/tlaplus/Examples has ~100 real specs. Each has a
manifest.json listing its TLC models with the expected result ("success",
"safety failure", "liveness failure") and how long the model took on the
examples' own CI. This script submits each model to a running service and
checks that the service returns the expected result.

Usage:
    git clone --depth 1 https://github.com/tlaplus/Examples.git ../tlaplus-examples
    uvicorn app.main:app &                 # start the service
    python benchmarks/run_tlaplus_examples.py ../tlaplus-examples

Options (see --help): only models up to a given runtime, a timeout factor,
how many jobs to submit at once, and where to write the results (JSON).
Use --rerun-failures with an earlier results file to retry only the mismatches.
"""

import argparse
import concurrent.futures
import json
import sys
import time
from pathlib import Path

import httpx

# Expected result in manifest.json -> job status in the service.
EXPECTED_STATUS = {"success": "passed", "safety failure": "failed", "liveness failure": "failed"}


def runtime_seconds(text: str) -> float:
    if ":" not in text:  # "unknown"
        return float("inf")
    hours, minutes, seconds = map(int, text.split(":"))
    return hours * 3600 + minutes * 60 + seconds


def find_models(repo: Path, max_runtime: float, only: set[str] | None) -> list[tuple[str, dict]]:
    """TLC models (exhaustive search) with a known expected result."""
    models = []
    for manifest in sorted(repo.glob("specifications/*/manifest.json")):
        for module in json.loads(manifest.read_text())["modules"]:
            for model in module.get("models", []):
                if (
                    model.get("mode") == "exhaustive search"
                    and model.get("result") in EXPECTED_STATUS
                    and runtime_seconds(model["runtime"]) <= max_runtime
                    and (only is None or model["path"] in only)
                ):
                    models.append((module["path"], model))
    return models


def run_model(api: str, repo: Path, module_path: str, model: dict, timeout_factor: int) -> dict:
    # Upload every .tla/.cfg in the model's folder: the spec usually EXTENDS its neighbours.
    folder = (repo / model["path"]).parent
    files = [("files", (p.name, p.read_bytes())) for p in sorted(folder.iterdir()) if p.suffix in (".tla", ".cfg")]
    timeout_s = int(max(120, timeout_factor * runtime_seconds(model["runtime"])))
    data = {"spec": Path(module_path).name, "config": Path(model["path"]).name, "timeout_s": str(timeout_s)}
    row = {"model": model["path"], "expected": model["result"], "expected_runtime": model["runtime"]}

    with httpx.Client(base_url=api, timeout=60) as client:
        response = client.post("/jobs", files=files, data=data)
        if response.status_code != 202:
            return row | {"status": f"HTTP {response.status_code}", "summary": response.text[:300], "ok": False}
        job_id = response.json()["id"]
        while (job := client.get(f"/jobs/{job_id}").json())["status"] in ("queued", "running"):
            time.sleep(1)

    result = job["result"] or {}
    return row | {
        "job": job_id,
        "status": job["status"],
        "summary": result.get("summary"),
        "details": result.get("details"),
        "distinct_states": result.get("distinct_states"),
        "duration_s": job["duration_s"],
        "ok": EXPECTED_STATUS[model["result"]] == job["status"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("repo", type=Path, help="clone of github.com/tlaplus/Examples")
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--max-runtime", type=float, default=60, help="skip models slower than this (seconds, per manifest)")
    parser.add_argument("--timeout-factor", type=int, default=3, help="job timeout = factor x manifest runtime (min 120 s)")
    parser.add_argument("--parallel", type=int, default=8, help="jobs submitted at once (the service still limits how many run)")
    parser.add_argument("--out", type=Path, default=Path("benchmark-results.json"))
    parser.add_argument("--rerun-failures", type=Path, help="earlier results file: only run its mismatches")
    args = parser.parse_args()

    only = None
    if args.rerun_failures:
        only = {row["model"] for row in json.loads(args.rerun_failures.read_text()) if not row["ok"]}
    models = find_models(args.repo, args.max_runtime, only)
    print(f"Running {len(models)} models against {args.api}", flush=True)

    rows = []
    with concurrent.futures.ThreadPoolExecutor(args.parallel) as pool:
        futures = [pool.submit(run_model, args.api, args.repo, m, model, args.timeout_factor) for m, model in models]
        for i, future in enumerate(concurrent.futures.as_completed(futures), 1):
            row = future.result()
            rows.append(row)
            mark = "OK " if row["ok"] else "BAD"
            print(f"[{i}/{len(models)}] {mark} {row['status']:8s} expected {row['expected']:16s} {row['model']}", flush=True)

    rows.sort(key=lambda r: r["model"])
    args.out.write_text(json.dumps(rows, indent=1))
    matched = sum(r["ok"] for r in rows)
    print(f"\n{matched}/{len(rows)} models gave the expected result. Results: {args.out}")
    for row in rows:
        if not row["ok"]:
            print(f"  {row['model']}: {row['status']} (expected {row['expected']}) {row.get('summary') or ''}")
    return 0 if matched == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
