import numpy as np
import pandas as pd
import xgboost as xgb

from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))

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

from features_velocity_experiment import (
    build_features as build_experimental_features,
    FEATURES as EXPERIMENTAL_FEATURES,
)
from features_velocity_experiment import base_module

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT.parent / "data/synthetic/v3/synthetic_transactions_behavioral_v3.csv"

OUT = ROOT / "reports/fraud/velocity_experiment"
OUT.mkdir(parents=True, exist_ok=True)

COST_FN, COST_FP = 5, 1

BASELINE_FEATURES = base_module.FEATURES

def pick_threshold(y, scores):
    candidates = np.unique(
        np.quantile(scores, np.linspace(0.90, 0.9999, 400))
    )
    return min(
        candidates,
        key=lambda t:
            COST_FN * ((scores < t) & (y == 1)).sum()
            + COST_FP * ((scores >= t) & (y == 0)).sum(),
    )

def evaluate(feature_set, model_name, y, scores, threshold, best_iteration=None):
    predictions = (scores >= threshold).astype(int)

    tn, fp, fn, tp = confusion_matrix(
        y, predictions, labels=[0, 1]
    ).ravel()

    return {
        "feature_set": feature_set,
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
        "best_iteration": best_iteration,
    }

if not DATA_PATH.exists():
    raise FileNotFoundError(f"Dataset not found: {DATA_PATH}")

raw = pd.read_csv(DATA_PATH)

print("Building baseline features...")
baseline = base_module.build_features(raw)

print("Building experimental features...")
experimental = build_experimental_features(raw)

def prepare_data(features):
    data = features.merge(
        raw[["txn_id", "fraud_label", "fraud_reason"]],
        on="txn_id",
        validate="one_to_one",
    )

    return (
        data[data["n_prior"] >= 20]
        .sort_values("timestamp")
        .reset_index(drop=True)
    )

datasets = {
    "Baseline_17": (prepare_data(baseline), BASELINE_FEATURES),
    "Velocity_20": (prepare_data(experimental), EXPERIMENTAL_FEATURES),
}

results = []
prediction_rows = []

for feature_set, (data, feature_cols) in datasets.items():

    q60, q80 = data["timestamp"].quantile([0.60, 0.80])

    train = data[data["timestamp"] <= q60]
    val = data[
        (data["timestamp"] > q60) &
        (data["timestamp"] <= q80)
    ]
    test = data[data["timestamp"] > q80]

    y_train = train["fraud_label"].to_numpy()
    y_val = val["fraud_label"].to_numpy()
    y_test = test["fraud_label"].to_numpy()

    print(f"\n===== {feature_set} =====")
    print("Features:", len(feature_cols))
    print(f"Train: {len(train)} rows, {int(y_train.sum())} frauds")
    print(f"Validation: {len(val)} rows, {int(y_val.sum())} frauds")
    print(f"Test: {len(test)} rows, {int(y_test.sum())} frauds")

    # Logistic Regression
    lr = make_pipeline(
        SimpleImputer(strategy="median"),
        StandardScaler(),
        LogisticRegression(
            class_weight="balanced",
            max_iter=2000,
        ),
    )

    lr.fit(train[feature_cols], y_train)

    lr_val = lr.predict_proba(val[feature_cols])[:, 1]
    lr_test = lr.predict_proba(test[feature_cols])[:, 1]

    lr_threshold = pick_threshold(y_val, lr_val)

    results.append(
        evaluate(
            feature_set, "Logistic Regression",
            y_test, lr_test, lr_threshold
        )
    )

    lr_predictions = test[
        ["txn_id", "user_id", "timestamp", "fraud_label", "fraud_reason"]
    ].copy()

    lr_predictions["feature_set"] = feature_set
    lr_predictions["model"] = "Logistic Regression"
    lr_predictions["score"] = lr_test
    lr_predictions["threshold"] = lr_threshold
    lr_predictions["predicted_label"] = (
        lr_test >= lr_threshold
    ).astype(int)

    prediction_rows.append(lr_predictions)

    # XGBoost
    scale_pos_weight = (
        (y_train == 0).sum() / (y_train == 1).sum()
    )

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
        train[feature_cols],
        y_train,
        eval_set=[(val[feature_cols], y_val)],
        verbose=False,
    )

    xgb_val = model.predict_proba(val[feature_cols])[:, 1]
    xgb_test = model.predict_proba(test[feature_cols])[:, 1]

    xgb_threshold = pick_threshold(y_val, xgb_val)

    results.append(
        evaluate(
            feature_set, "XGBoost",
            y_test, xgb_test, xgb_threshold,
            model.best_iteration,
        )
    )

    xgb_predictions = test[
        ["txn_id", "user_id", "timestamp", "fraud_label", "fraud_reason"]
    ].copy()

    xgb_predictions["feature_set"] = feature_set
    xgb_predictions["model"] = "XGBoost"
    xgb_predictions["score"] = xgb_test
    xgb_predictions["threshold"] = xgb_threshold
    xgb_predictions["predicted_label"] = (
        xgb_test >= xgb_threshold
    ).astype(int)

    prediction_rows.append(xgb_predictions)

    print("XGBoost best iteration:", model.best_iteration)

results_df = pd.DataFrame(results)
predictions_df = pd.concat(prediction_rows, ignore_index=True)

results_path = OUT / "benchmark_comparison.csv"
predictions_path = OUT / "transaction_predictions.csv"

results_df.to_csv(results_path, index=False)
predictions_df.to_csv(predictions_path, index=False)

print("\n===== FINAL COMPARISON =====")
print(results_df.to_string(index=False))

print(f"\nSaved results: {results_path}")
print(f"Saved predictions: {predictions_path}")
