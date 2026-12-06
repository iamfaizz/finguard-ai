"""Use Member A's unmodified feature builder; adapt unavailable CSV fields explicitly."""
import pandas as pd
try:
    from fraud_features import FEATURES, build_features
except ModuleNotFoundError as exc:
    if exc.name != "fraud_features":
        raise
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("fraud_features", Path(__file__).resolve().parents[2] / "ml-fraud" / "src" / "features.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    FEATURES, build_features = module.FEATURES, module.build_features


def score_payload(history):
    if not history:
        raise ValueError("Empty transaction history")

    current_device_missing = not getattr(history[-1], "device", None)
    current_location_missing = not getattr(history[-1], "location", None)

    rows = [dict(txn_id=t.id, user_id=t.user_id,
                 timestamp=pd.Timestamp(t.timestamp).tz_localize(None),
                 amount=float(t.amount), merchant=t.merchant,
                 category=t.category or 'Uncategorized', txn_type=t.txn_type,
                 balance=float(t.balance) if t.balance is not None else float('nan'),
                 device=t.device or "__UNKNOWN_DEVICE__",
                 location=t.location or "__UNKNOWN_LOCATION__") for t in history]
    row = build_features(pd.DataFrame(rows)).iloc[-1].copy()
    if current_device_missing:
        row["is_new_device"] = 0
    if current_location_missing:
        row["is_new_city"] = 0
    # Preserve undefined numeric features as null. XGBoost handles these
    # as missing values, matching the model's training behavior.
    ints = {'n_prior','is_debit','hour','is_night','day_of_week','is_new_merchant','is_new_device','is_new_city','txn_10m','txn_1h','txn_24h'}
    result = {}
    for key in FEATURES:
        value = row[key]
        if pd.isna(value):
            result[key] = None
            continue
        v = float(value)
        result[key] = int(v) if key in ints else v
    return result
