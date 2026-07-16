# DATA 789 Project 2 - Real-Time Fraud Detection System

A real-time fraud detection pipeline for TrustBank: transactions flow through
Kafka, a streaming consumer computes rolling per-customer features into
Redis, and a FastAPI service scores transactions in milliseconds using those
features. Fully containerized, with a zero-downtime blue-green deployment
demo. Runs entirely locally — no cloud account required.

Full design writeups are in [`docs/`](docs/) — see the end of this README
for a guide to each one.

## Quick Start

```bash
cp .env.example .env
python data/generate_seed.py          # deterministic 6,000-row seed dataset
python -m src.models.train            # trains the logistic regression model
                                       # (optional — a rule-based fallback works out of the box)

docker compose up --build
# API:        http://localhost:8000        (interactive docs at /docs)
# Kafka host: localhost:29092
```

`generate_seed.py` and `train.py` run on your host, outside Docker — make
sure `pip install -r requirements.txt` has been run in whatever local Python
environment you use for them.

## System Overview

```
Transaction Simulator --> Kafka (transactions, 3 partitions, keyed by customer_id)
                              |
                              v
                    Feature Processor (sliding per-customer window)
                              |
                              v
                    Redis (features:{customer_id}, TTL 48h)
                              |
                              v
                    FastAPI /predict, /predict_batch
```

Five services run under `docker compose up`: `kafka`, `redis`, `api`,
`feature-processor`, and `simulator`. Full architecture detail — partition
design, windowing semantics, delivery guarantees — is in
[`docs/architecture.md`](docs/architecture.md).

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness check |
| `GET` | `/model/info` | Which model is currently loaded |
| `POST` | `/predict` | Score a single transaction |
| `POST` | `/predict_batch` | Score a list of transactions in one call |

```bash
curl -s -X POST http://localhost:8000/predict \
  -H "Content-Type: application/json" \
  -d '{"customer_id":"CUST0001","amount":42.0,"merchant_category":"grocery","is_online":false,"timestamp":"2026-01-01T00:00:00Z"}'
```

Full endpoint design and containerization details:
[`docs/api_and_containerization.md`](docs/api_and_containerization.md).

## Testing

```bash
pip install -r requirements.txt

# Unit / integration tests (windowing exact-match fixture, feature store,
# API contract). Redis-dependent tests auto-skip if Redis isn't reachable.
pytest -q tests/

# /predict load test — writes results.json
python tests/test_performance.py --n 1000 --url http://localhost:8000

# Redis retrieval latency benchmark (run on host, not in Docker; needs
# `pip install -r requirements.txt` in that environment)
python -m tests.measure_redis_latency --n 1000
```

Results and analysis: [`docs/performance.md`](docs/performance.md).

## Blue-Green Deployment (no Kubernetes)

```bash
docker compose -f deployment/docker-compose.blue-green.yml up --build
bash deployment/switch_traffic.sh     # flip blue <-> green; run again to roll back
# stable endpoint: http://localhost:8080
```

Design, health-gating, rollback, and a Kubernetes-mapping discussion:
[`docs/blue_green_design.md`](docs/blue_green_design.md).

**Note:** stop this stack (`docker compose -f deployment/docker-compose.blue-green.yml down`)
before running performance tests against the main stack — running both
simultaneously measurably contends for Docker Desktop's shared resource pool
(see `docs/performance.md`, Section 2, for what that looked like when it
happened here).

## Transaction Schema

```json
{"transaction_id":"...","customer_id":"CUST0001","amount":1500.0,
 "merchant_category":"online_retail","is_online":true,"timestamp":"2026-01-01T00:50:00Z"}
```

The feature store writes `{"transaction_count": int, "avg_amount": float}`
under `features:{customer_id}`.

## Infrastructure Issues Found & Fixed

Three real bugs were found and fixed in the provided/default infrastructure
config while bringing this system up — documented in detail (root cause,
evidence, fix) in the relevant design docs rather than repeated here:

- Kafka healthcheck referencing a binary not on `PATH` — [`docs/architecture.md`](docs/architecture.md#6-known-infrastructure-issues-found--fixed)
- Missing single-broker Kafka replication overrides — [`docs/architecture.md`](docs/architecture.md#6-known-infrastructure-issues-found--fixed)
- A macOS/Docker Desktop single-file bind-mount staleness issue in the blue-green nginx config — [`docs/blue_green_design.md`](docs/blue_green_design.md#5-evidence)

## Docs Index

| Doc | Covers |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | Kafka topic/partition design, windowing, delivery semantics, Redis store design + measured latency |
| [`docs/api_and_containerization.md`](docs/api_and_containerization.md) | API/Pydantic design, `/predict` flow, Dockerfile + compose approach |
| [`docs/blue_green_design.md`](docs/blue_green_design.md) | Blue-green strategy, cutover, rollback, Kubernetes mapping, zero-downtime evidence |
| [`docs/performance.md`](docs/performance.md) | Load test results, bottleneck analysis, the optimization attempted (and one that was tried and rejected) |
| [`docs/demo_script.md`](docs/demo_script.md) | Script used for the recorded live demonstration |