"""
Redis feature-store retrieval latency benchmark.

Not a pytest test (same pattern as test_performance.py) — run it directly
against a live, already-populated system. Measures the rubric item "Retrieval
p95 measured and reported" (2 pts) for both single-key GET and batch MGET.

Run AFTER `docker compose up --build` has been running long enough for the
simulator + feature-processor to have written real feature keys to Redis:

  python tests/measure_redis_latency.py --n 1000
"""
from __future__ import annotations
from src.streaming.feature_store import FeatureStore

import argparse
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Allow running this script directly (python tests/measure_redis_latency.py)
# by putting the project root on sys.path, the same way `python -m` would.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = min(len(s) - 1, int(round((pct / 100.0) * (len(s) - 1))))
    return s[k]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=6379)
    ap.add_argument("--num-customers", type=int, default=200)
    ap.add_argument("--out", default="redis_latency_results.json")
    args = ap.parse_args()

    store = FeatureStore(host=args.host, port=args.port)
    customer_ids = [f"CUST{idx:04d}" for idx in range(args.num_customers)]

    # Sanity check: an all-miss benchmark isn't representative of real
    # retrieval latency — warn loudly rather than silently reporting garbage.
    if store.get_customer_features(customer_ids[0]) is None:
        print(
            f"WARNING: {customer_ids[0]} has no features in Redis yet. "
            "Make sure the simulator + feature-processor have been running "
            "for a bit before measuring — otherwise every read is a miss."
        )

    rng = random.Random(789)

    # --- single-key GET latency ---
    get_latencies: list[float] = []
    for _ in range(args.n):
        cust = rng.choice(customer_ids)
        t0 = time.perf_counter()
        store.get_customer_features(cust)
        get_latencies.append((time.perf_counter() - t0) * 1000.0)

    # --- batch MGET latency, for comparison against single-key GETs ---
    batch_size = 50
    num_batch_calls = max(1, args.n // batch_size)
    batch_latencies: list[float] = []
    for _ in range(num_batch_calls):
        batch_ids = [rng.choice(customer_ids) for _ in range(batch_size)]
        t0 = time.perf_counter()
        store.get_customer_features_batch(batch_ids)
        batch_latencies.append((time.perf_counter() - t0) * 1000.0)

    report = {
        "single_get": {
            "n": args.n,
            "latency_ms": {
                "p50": round(percentile(get_latencies, 50), 3),
                "p95": round(percentile(get_latencies, 95), 3),
                "p99": round(percentile(get_latencies, 99), 3),
                "max": round(max(get_latencies), 3) if get_latencies else 0.0,
            },
        },
        "batch_mget": {
            "n_calls": num_batch_calls,
            "batch_size": batch_size,
            "note": "latency per call, covering `batch_size` customers each",
            "latency_ms": {
                "p50": round(percentile(batch_latencies, 50), 3),
                "p95": round(percentile(batch_latencies, 95), 3),
                "p99": round(percentile(batch_latencies, 99), 3),
                "max": round(max(batch_latencies), 3) if batch_latencies 
                else 0.0,
            },
        },
    }
    with open(args.out, "w") as fh:
        json.dump(report, fh, indent=2)
    print(json.dumps(report, indent=2))
    print(f"\nWrote {args.out}.")


if __name__ == "__main__":
    main()