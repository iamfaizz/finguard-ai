import json
from pathlib import Path

import numpy as np
import pandas as pd
import shap
import xgboost as xgb

from src.features import build_features
from src.explain import top_reasons

raw = pd.read_csv(
    "../data/synthetic/v3/synthetic_transactions_behavioral_v3.csv"
)

with open("artifacts/fraud_v2_meta.json") as f:
    meta = json.load(f)

features = build_features(raw)

data = features.merge(
    raw[["txn_id", "fraud_label"]],
    on="txn_id",
    validate="one_to_one"
)

data = data[data["n_prior"] >= 20].sort_values("timestamp")

# Final 20% chronological test set
test_start = data["timestamp"].quantile(0.80)
test = data[data["timestamp"] > test_start].copy()

# Select 20 actual fraud cases reproducibly
review = (
    test[test["fraud_label"] == 1]
    .sample(n=20, random_state=42)
    .sort_values("timestamp")
)

X = review[meta["features"]]

model = xgb.XGBClassifier()
model.load_model("artifacts/fraud_v2.json")

scores = model.predict_proba(X)[:, 1]

explainer = shap.TreeExplainer(model)
shap_values = np.asarray(explainer.shap_values(X))

if shap_values.ndim == 3:
    shap_values = shap_values[:, :, 1]

rows = []

for i, (_, txn) in enumerate(review.iterrows()):
    score = float(scores[i])

    if score >= meta["threshold"]:
        risk = "HIGH"
    elif score >= 0.45:
        risk = "MEDIUM"
    else:
        risk = "LOW"

    reasons = top_reasons(
        shap_values[i],
        txn,
        meta["features"],
        k=3
    )

    row = {
        "txn_id": txn["txn_id"],
        "timestamp": txn["timestamp"],
        "actual_fraud_label": int(txn["fraud_label"]),
        "model_score": round(score, 6),
        "risk_level": risk,
    }

    # Include all 17 feature values for independent verification
    for feature in meta["features"]:
        row[feature] = txn[feature]

    row.update({
        "reason_1": reasons[0] if len(reasons) > 0 else "",
        "reason_2": reasons[1] if len(reasons) > 1 else "",
        "reason_3": reasons[2] if len(reasons) > 2 else "",
        "reviewer_name": "",
        "reason_1_verdict": "",
        "reason_2_verdict": "",
        "reason_3_verdict": "",
        "reviewer_comments": "",
    })

    rows.append(row)

output = Path("reports/fraud/shap_20_case_review_enhanced.csv")
pd.DataFrame(rows).to_csv(output, index=False)

print("Enhanced review file generated.")
print("Cases:", len(rows))
print("Feature columns:", len(meta["features"]))
print("Saved to:", output)
