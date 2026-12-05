import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb

from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix,
)

ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ROOT.parent

DATASETS = {
    "V2": Path("/tmp/synthetic_transactions_behavioral_v2.csv"),
    "V3": PROJECT_ROOT / "data/synthetic/v3/synthetic_transactions_behavioral_v3.csv",
}

OUT = ROOT / "reports/fraud/v2_v3_comparison"
OUT.mkdir(parents=True, exist_ok=True)

COST_FN, COST_FP = 5, 1

# Load the exact feature implementation used for V2.
FEATURES_PATH = Path("/tmp/features_v2.py")
if not FEATURES_PATH.exists():
    raise FileNotFoundError(f"Missing {FEATURES_PATH}")

spec = importlib.util.spec_from_file_location("features_v2", FEATURES_PATH)
feature_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feature_module)

build_features = feature_module.build_features
FEATURES = feature_module.FEATURES


def pick_threshold(y, scores):
    candidates = np.unique(
        np.quantile(scores, np.linspace(0.90, 0.9999, 400))
    )
    return min(
        candidates,
        key=lambda t: COST_FN * ((scores < t) & (y == 1)).sum()
        + COST_FP * ((scores >= t) & (y == 0)).sum(),
    )


def evaluate(dataset, model_name, y, scores, threshold):
    predictions = (scores >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(
        y, predictions, labels=[0, 1]
    ).ravel()

    return {
        "dataset": dataset,
        "model": model_name,
        "threshold": float(threshold),
        "pr_auc": average_precision_score(y, scores),
        "precision": precision_score(y, predictions, zero_division=0),
        "recall": recall_score(y, predictions, zero_division=0),
        "f1": f1_score(y, predictions, zero_division=0),
        "TP": int(tp),
        "FP": int(fp),
        "FN": int(fn),
        "TN": int(tn),
        "cost": int(COST_FN * fn + COST_FP * fp),
    }


results = []
prediction_rows = []

for dataset_name, path in DATASETS.items():
    if not path.exists():
        raise FileNotFoundError(f"{dataset_name} dataset not found: {path}")

    raw = pd.read_csv(path)
    features = build_features(raw)

    data = features.merge(
        raw[["txn_id", "fraud_label", "fraud_reason"]],
        on="txn_id",
        validate="one_to_one",
    )

    data = (
        data[data["n_prior"] >= 20]
        .sort_values("timestamp")
        .reset_index(drop=True)
    )

    q60, q80 = data["timestamp"].quantile([0.60, 0.80])

    train = data[data["timestamp"] <= q60]
    val = data[
        (data["timestamp"] > q60) & (data["timestamp"] <= q80)
    ]
    test = data[data["timestamp"] > q80]

    y_train = train["fraud_label"].to_numpy()
    y_val = val["fraud_label"].to_numpy()
    y_test = test["fraud_label"].to_numpy()

    print(f"\n===== {dataset_name} =====")
    print(f"Train: {len(train)} rows, {int(y_train.sum())} frauds")
    print(f"Validation: {len(val)} rows, {int(y_val.sum())} frauds")
    print(f"Test: {len(test)} rows, {int(y_test.sum())} frauds")

    # Logistic Regression — original V2 configuration.
    lr = make_pipeline(
        SimpleImputer(strategy="median"),
        StandardScaler(),
        LogisticRegression(class_weight="balanced", max_iter=2000),
    )
    lr.fit(train[FEATURES], y_train)

    lr_val = lr.predict_proba(val[FEATURES])[:, 1]
    lr_test = lr.predict_proba(test[FEATURES])[:, 1]
    lr_threshold = pick_threshold(y_val, lr_val)

    lr_predictions = test[["txn_id", "user_id", "timestamp", "fraud_label", "fraud_reason"]].copy()
    lr_predictions["dataset"] = dataset_name
    lr_predictions["model"] = "Logistic Regression"
    lr_predictions["score"] = lr_test
    lr_predictions["threshold"] = float(lr_threshold)
    lr_predictions["predicted_label"] = (lr_test >= lr_threshold).astype(int)
    prediction_rows.append(lr_predictions)

    results.append(
        evaluate(dataset_name, "Logistic Regression",
                 y_test, lr_test, lr_threshold)
    )

    # XGBoost — original V2 configuration.
    scale_pos_weight = (y_train == 0).sum() / (y_train == 1).sum()

    model = xgb.XGBClassifier(
        n_estimators=500,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        scale_pos_weight=scale_pos_weight,
        tree_method="hist",
        eval_metric="aucpr",
        early_stopping_rounds=30,
        random_state=42,
        n_jobs=-1,
    )

    model.fit(
        train[FEATURES],
        y_train,
        eval_set=[(val[FEATURES], y_val)],
        verbose=False,
    )

    xgb_val = model.predict_proba(val[FEATURES])[:, 1]
    xgb_test = model.predict_proba(test[FEATURES])[:, 1]
    xgb_threshold = pick_threshold(y_val, xgb_val)

    xgb_predictions = test[["txn_id", "user_id", "timestamp", "fraud_label", "fraud_reason"]].copy()
    xgb_predictions["dataset"] = dataset_name
    xgb_predictions["model"] = "XGBoost"
    xgb_predictions["score"] = xgb_test
    xgb_predictions["threshold"] = float(xgb_threshold)
    xgb_predictions["predicted_label"] = (xgb_test >= xgb_threshold).astype(int)
    prediction_rows.append(xgb_predictions)

    results.append(
        evaluate(dataset_name, "XGBoost",
                 y_test, xgb_test, xgb_threshold)
    )

    print("XGBoost best iteration:", model.best_iteration)

# Save only to the new comparison directory.
results_df = pd.DataFrame(results)
output_path = OUT / "benchmark_comparison.csv"
results_df.to_csv(output_path, index=False)

predictions_df = pd.concat(prediction_rows, ignore_index=True)
predictions_path = OUT / "transaction_predictions.csv"
predictions_df.to_csv(predictions_path, index=False)

print("\n===== FINAL COMPARISON =====")
print(results_df.to_string(index=False))
print(f"\nSaved results: {output_path}")
print(f"Saved predictions: {predictions_path}")
