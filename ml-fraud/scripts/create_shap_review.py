import json
from pathlib import Path

import numpy as np
import pandas as pd
import shap
import xgboost as xgb

from src.features import build_features
from src.explain import top_reasons

DATA_PATH = Path("../data/synthetic/v3/synthetic_transactions_behavioral_v3.csv")
META_PATH = Path("artifacts/fraud_v2_meta.json")
MODEL_PATH = Path("artifacts/fraud_v2.json")
OUTPUT_PATH = Path("reports/fraud/shap_20_case_review.csv")

raw = pd.read_csv(DATA_PATH)

with open(META_PATH) as f:
    meta = json.load(f)

features = build_features(raw)

data = features.merge(
    raw[["txn_id", "fraud_label"]],
    on="txn_id",
    validate="one_to_one"
)

data = data[data["n_prior"] >= 20].sort_values("timestamp")

# Use the final 20% chronological test portion
test_start = data["timestamp"].quantile(0.80)
test = data[data["timestamp"] > test_start].copy()

# Select only actual fraud cases
fraud_cases = test[test["fraud_label"] == 1]

if len(fraud_cases) < 20:
    raise RuntimeError("Fewer than 20 fraud cases are available")

# Reproducible random selection
review = fraud_cases.sample(n=20, random_state=42).sort_values("timestamp")

X = review[meta["features"]]

model = xgb.XGBClassifier()
model.load_model(str(MODEL_PATH))

scores = model.predict_proba(X)[:, 1]

explainer = shap.TreeExplainer(model)
shap_values = np.asarray(explainer.shap_values(X))

if shap_values.ndim == 3:
    shap_values = shap_values[:, :, 1]

rows = []

for i, (_, transaction) in enumerate(review.iterrows()):
    score = float(scores[i])

    if score >= meta["threshold"]:
        risk = "HIGH"
    elif score >= 0.45:
        risk = "MEDIUM"
    else:
        risk = "LOW"

    reasons = top_reasons(
        shap_values[i],
        transaction,
        meta["features"],
        k=3
    )

    rows.append({
        "txn_id": transaction["txn_id"],
        "timestamp": transaction["timestamp"],
        "actual_fraud_label": int(transaction["fraud_label"]),
        "model_score": round(score, 6),
        "risk_level": risk,
        "reason_1": reasons[0] if len(reasons) > 0 else "",
        "reason_2": reasons[1] if len(reasons) > 1 else "",
        "reason_3": reasons[2] if len(reasons) > 2 else "",
        "review_status": "",
        "reviewer_comments": ""
    })

result = pd.DataFrame(rows)
result.to_csv(OUTPUT_PATH, index=False)

print("SHAP review file generated successfully.")
print("Cases selected:", len(result))
print("Risk distribution:")
print(result["risk_level"].value_counts())
print("Cases with no generated reasons:", sum(
    (result[["reason_1", "reason_2", "reason_3"]] == "").all(axis=1)
))
print("Saved to:", OUTPUT_PATH)
