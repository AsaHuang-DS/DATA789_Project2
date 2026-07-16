# Performance Testing & Analysis

## 1. Latency & Throughput

Measured with the provided harness (`tests/test_performance.py --n 1000 --url
http://localhost:8000`) against the full running system (Kafka, Redis,
feature-processor, and simulator all active — not an isolated API).

Three consecutive runs, environment controlled (see Section 2):

| Run | p50 (ms) | p95 (ms) | p99 (ms) | max (ms) | Throughput (rps) |
|---|---|---|---|---|---|
| 1 | 1.71 | 2.54 | 3.74 | 45.76 | 500.8 |
| 2 | 1.71 | 2.56 | 3.86 | 40.03 | 514.3 |
| 3 | 1.75 | 2.57 | 3.35 | 7.07 | 516.2 |

Zero errors (non-200 responses) across all 3,000 requests. Results are
tightly clustered (p95 within a 0.03ms band across runs), indicating a stable
system under this load — not a single lucky measurement. This comfortably
clears the project's own 100ms p95 stretch target by roughly 40x.

The `max` column's variance (7ms–46ms) across otherwise near-identical runs
is itself worth noting: individual outlier requests occasionally hit garbage
collection pauses or OS scheduling jitter, which is normal and expected —
it's why we report percentiles rather than max as the headline number.

## 2. Methodology Note: Controlling for Environment Contamination

An earlier test run (not included above) showed noticeably worse numbers —
p95 of 3.38ms and throughput of only 456 rps, against otherwise identical
code and load parameters. Investigation (`docker ps`) revealed the Step 7
blue-green demo stack (a second nginx + two more API containers + a second
Redis) had been left running in the background for several hours. Docker
Desktop for Mac runs all containers inside a single shared Linux VM with a
fixed CPU/memory allocation — so a second, mostly-idle stack was still
competing for that same resource pool during the load test's request burst.

**Fix:** `docker compose -f deployment/docker-compose.blue-green.yml down`
before any performance measurement. The reported numbers above were taken
with only the primary stack's 5 containers running. This is a real,
practical lesson about load testing on a shared-resource development
machine, not just a footnote — an unrelated idle container measurably
affected results here, and would be easy to miss without explicitly checking
`docker ps` before trusting a number.

## 3. Bottleneck Analysis & Optimization

**Where the time goes:** `/predict` does three things — a Redis `GET`
(measured separately in `docs/architecture.md`: p95 ≈ 0.43ms), the actual
fraud-scoring call (`detector.predict()`), and FastAPI/Pydantic request
parsing plus response serialization. Of these, `detector.predict()` was
disproportionately expensive relative to the trivial amount of real
computation a single logistic-regression inference requires (a dot product
and a sigmoid).

**Investigating why, in three steps:**

1. **Observation:** every call to `detector.predict()` printed a
   `UserWarning` from scikit-learn: *"X does not have valid feature names,
   but LogisticRegression was fitted with feature names."* This happens
   because `src/models/train.py` fits the model on a pandas DataFrame (named
   columns), while `fraud_detector.py` passes a plain Python list at
   inference time.

2. **First hypothesis (wrong) — fix the mismatch with a DataFrame.**
   Wrapping the inference input in a `pandas.DataFrame` with matching column
   names eliminates the warning at its source. Testing this directly showed
   it made things **13x slower** (0.0975ms → 1.345ms per call), not faster —
   constructing a DataFrame object on every single request costs far more
   than whatever sklearn's internal validation was doing.

3. **Real root cause (verified) — the warning's own overhead, not the
   validation it represents.** A controlled A/B, changing only whether the
   warning was suppressed (same process, same input, same everything else):

   | | ms/call |
   |---|---|
   | Warning firing on every call (original code) | 0.2525 |
   | Warning suppressed at the source | 0.0886 |

   A **64.9% reduction** — confirming the cost was Python's warning
   machinery itself (constructing and filtering the warning object on every
   call), not the array validation logic underneath it.

**Fix applied** (`src/api/fraud_detector.py`): a precisely-scoped
`warnings.filterwarnings("ignore", message="X does not have valid feature
names", category=UserWarning)`, rather than a blanket suppression of all
warnings — anything unrelated still surfaces normally.

**What this analysis does and doesn't claim:** the 64.9% figure is a
rigorous, controlled, single-variable measurement of the fix's effect on
`detector.predict()` in isolation. It is **not** claimed as the end-to-end
`/predict` latency improvement — the "before" and "after" end-to-end
measurements in this project were taken hours apart under different system
conditions (see Section 2), so attributing the full end-to-end delta to this
one change would overstate the evidence. The honest claim is: the model-
scoring component is now verifiably ~65% cheaper per call, and the
end-to-end system as currently measured sits at p95 ≈ 2.5ms — both true,
neither overstating the other.

## 4. If Pushed Further

Not implemented here (current numbers are already ~40x under target), but
worth naming as the next lever: `detector.predict()` still does per-call
list construction (`[[float(...) for name in self.feature_order]]`) and a
fresh `predict_proba()` call into sklearn's C-level code for a single row.
At meaningfully higher load, batching predictions (already supported via
`/predict_batch`, which shares one Redis round-trip across many customers)
would amortize both the Python-level overhead and sklearn's per-call
dispatch cost across many rows at once — the same principle already applied
to Redis retrieval via `MGET`.