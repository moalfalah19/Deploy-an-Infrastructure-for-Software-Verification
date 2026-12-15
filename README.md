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

- TLC – Explicit-state model checking.
- Apalache – Symbolic model checking.
- TLAPS – Proof verification.

## Repository structure

| Directory | Description |
|-----------|-------------|
| verification-service | Final implementation |
| prototypes | Earlier implementations developed during the project |
| experiments | Initial experiments with TLC and Isabelle |
| tlaplus-examples | External specifications used for benchmarking |
| docs | Project documentation |

## Getting started

Requirements:

- Python 3.11 or newer
- Docker

```bash
cd verification-service
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
./scripts/build_sandbox.sh
uvicorn app.main:app
```

The interactive API documentation is available at
http://localhost:8000/docs.

See the [service documentation](verification-service/README.md)
for configuration, examples and testing instructions.

## Authors

- Ahmad Mohammad Debsouzeit
- Mohanad Nafi Al-Falah

## Supervisors

- Nejm Saadallah
- Daniel Osmundsen Dirdal