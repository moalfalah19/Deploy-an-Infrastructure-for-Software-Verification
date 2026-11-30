#!/usr/bin/env python3
"""Prove a safety property with an inductive invariant, as three Apalache jobs.

A model checker normally looks at executions up to some length. An inductive
invariant IndInv proves a property for executions of ANY length:

    1. Init => IndInv              IndInv holds in every initial state
    2. IndInv /\\ Next => IndInv'   every step keeps IndInv
    3. IndInv => Safe              IndInv implies the property we care about

This script submits the three jobs to a running verification service, waits,
and reports the result. The proof holds only if all three pass.

Usage:
    python scripts/prove_inductive_invariant.py examples/inductive-invariant \\
        --spec Even --ind-inv IndInv --safe Safe

    # A spec with several modules, and a separate "any state satisfying IndInv" operator:
    python scripts/prove_inductive_invariant.py path/to/InductiveInvariant \\
        --spec Apa_Beefy_inductive --ind-init IndInit --ind-inv IndInv --safe Safe --timeout 3600
"""

import argparse
import sys
import time
from pathlib import Path

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="folder with the .tla files")
    parser.add_argument("--spec", help="main module (needed when the folder has several .tla files)")
    parser.add_argument("--init", default="Init", help="initial-state operator (default Init)")
    parser.add_argument("--next", default="Next", help="transition operator (default Next)")
    parser.add_argument("--ind-inv", required=True, help="the inductive invariant")
    parser.add_argument("--ind-init", help="operator describing any state that satisfies the invariant (default: --ind-inv)")
    parser.add_argument("--safe", required=True, help="the safety property to prove")
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--api-key", help="value for the X-API-Key header, if the server needs one")
    parser.add_argument("--timeout", type=int, default=600, help="time limit per job in seconds")
    args = parser.parse_args()

    ind_init = args.ind_init or args.ind_inv
    steps = [
        (f"1. {args.init} => {args.ind_inv}", dict(init=args.init, inv=args.ind_inv, length=0)),
        (f"2. {args.ind_inv} /\\ {args.next} => {args.ind_inv}'", dict(init=ind_init, inv=args.ind_inv, length=1)),
        (f"3. {args.ind_inv} => {args.safe}", dict(init=ind_init, inv=args.safe, length=0)),
    ]
    files = [("files", (p.name, p.read_bytes())) for p in sorted(args.folder.glob("*.tla"))]
    if not files:
        sys.exit(f"No .tla files in {args.folder}")

    headers = {"X-API-Key": args.api_key} if args.api_key else {}
    with httpx.Client(base_url=args.api, headers=headers, timeout=60) as client:
        jobs = []
        for title, options in steps:
            data = {"tool": "apalache", "next": args.next, "timeout_s": str(args.timeout), **options}
            if args.spec:
                data["spec"] = args.spec
            response = client.post("/jobs", files=files, data={k: str(v) for k, v in data.items()})
            if response.status_code != 202:
                sys.exit(f"Could not submit step {title}: HTTP {response.status_code} {response.text}")
            jobs.append((title, response.json()["id"]))
            print(f"submitted  {title}   (job {jobs[-1][1]})", flush=True)

        results = []
        for title, job_id in jobs:
            while (job := client.get(f"/jobs/{job_id}").json())["status"] in ("queued", "running"):
                time.sleep(2)
            results.append(job)
            duration = f"{job['duration_s']:.0f} s" if job["duration_s"] is not None else "-"
            print(f"{job['status']:8s}   {title}   {duration}   {job['result']['summary']}", flush=True)
            if job["status"] == "failed":
                for state in job["result"]["trace"]:
                    print(f"             state {state['index']}: {state['variables']}")
            elif job["status"] != "passed" and job["result"].get("details"):
                print("             " + job["result"]["details"].replace("\n", "\n             "))

    if all(job["status"] == "passed" for job in results):
        print(f"\nProved: {args.safe} holds in every reachable state, for executions of any length.")
        return 0
    print("\nNot proved: all three steps must pass.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
