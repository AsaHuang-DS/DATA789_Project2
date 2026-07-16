"""
FastAPI serving app.

PROVIDED: app setup, model/feature-store load at startup, /health, /model/info,
and the request/response schemas (so input validation → HTTP 422 
works for free).YOU IMPLEMENT: the bodies of /predict and /predict_batch 
(graded: FastAPI Serving, 16 pts).
"""
from __future__ import annotations

import time
from typing import List, Optional

from fastapi import FastAPI
from pydantic import BaseModel

from src.api.fraud_detector import FraudDetector
from src.streaming.feature_store import FeatureStore

app = FastAPI(title="TrustBank Fraud Detection API")

# Loaded once at startup (do NOT load the model per-request).
detector = FraudDetector()
store = FeatureStore()


class Transaction(BaseModel):
    customer_id: str
    amount: float
    merchant_category: str
    is_online: bool
    timestamp: str
    transaction_id: Optional[str] = None


class FraudPrediction(BaseModel):
    transaction_id: Optional[str] = None
    fraud_probability: float
    is_fraud: int
    model_version: str
    latency_ms: float


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/model/info")
async def model_info():
    return {"model_version": detector.model_version}


@app.post("/predict", response_model=FraudPrediction)
async def predict_fraud(txn: Transaction):
    """TODO (students):
    1. look up customer features:  store.get_customer_features(txn.customer_id)
    2. merge them with the transaction fields into one dict
    3. score:  detector.predict(merged)
    4. measure latency and return a FraudPrediction
    Invalid input already returns HTTP 422 automatically (Pydantic)."""
    start = time.perf_counter()

    # A brand-new customer has no features yet (cold start) -> treat as empty,
    # not an error. The rule-based fallback in fraud_detector.py already
    # tolerates missing avg_amount / transaction_count gracefully.
    features = store.get_customer_features(txn.customer_id) or {}

    # Transaction fields win on overlap: they describe *this* event, while
    # the store holds historical aggregates. There's no actual key overlap
    # today, but this ordering keeps behavior correct if that ever changes.
    merged = {**features, **txn.model_dump()}

    result = detector.predict(merged)
    latency_ms = (time.perf_counter() - start) * 1000.0

    return FraudPrediction(
        transaction_id=txn.transaction_id,
        fraud_probability=result["fraud_probability"],
        is_fraud=result["is_fraud"],
        model_version=result["model_version"],
        latency_ms=round(latency_ms, 3),
    )


@app.post("/predict_batch", response_model=List[FraudPrediction])
async def predict_fraud_batch(txns: List[Transaction]):
    """TODO (students): batch version of /predict — retrieve features 
    for all customers in one call (store.get_customer_features_batch) 
    and score each."""
    if not txns:
        return []

    # ONE Redis round-trip for every customer in the batch, instead of N
    # separate get_customer_features() calls — this is the whole point of
    # the batch endpoint.
    customer_ids = [txn.customer_id for txn in txns]
    features_by_customer = store.get_customer_features_batch(customer_ids)

    predictions: List[FraudPrediction] = []
    for txn in txns:
        t0 = time.perf_counter()
        features = features_by_customer.get(txn.customer_id) or {}
        merged = {**features, **txn.model_dump()}
        result = detector.predict(merged)
        latency_ms = (time.perf_counter() - t0) * 1000.0

        predictions.append(FraudPrediction(
            transaction_id=txn.transaction_id,
            fraud_probability=result["fraud_probability"],
            is_fraud=result["is_fraud"],
            model_version=result["model_version"],
            latency_ms=round(latency_ms, 3),
        ))
    return predictions