import json
import os
from datetime import datetime, timezone
import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split

MODEL_VERSION = "2.0.0"
FEATURE_COLUMNS = ["clicks", "views", "stock", "base_price"]


def generate_synthetic_data(num_samples: int = 15000):
    rng = np.random.default_rng(42)
    clicks = rng.integers(0, 5000, num_samples)
    views = clicks + rng.integers(0, 2000, num_samples)
    stock = rng.integers(0, 250, num_samples)
    base_price = rng.uniform(5.0, 500.0, num_samples)

    ctr = clicks / (views + 1)
    demand_pressure = (clicks / 5000) * 0.5 + (ctr * 0.5)
    scarcity = np.where(stock == 0, 0, np.where(stock <= 20, 1.0 - (stock / 20.0), 0))
    clearance = np.where(stock > 100, (stock - 100) / 150.0, 0)

    multiplier = 1.0 + (demand_pressure * 0.8) + (scarcity * 0.5) - (clearance * 0.3)
    multiplier = np.clip(multiplier, 0.23, 2.0)

    X = pd.DataFrame({
        "clicks": clicks,
        "views": views,
        "stock": stock,
        "base_price": base_price,
    })[FEATURE_COLUMNS]
    y = multiplier
    return X, y


def train_model():
    print("Generating synthetic training data...")
    X, y = generate_synthetic_data()
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

    print("Training RandomForestRegressor...")
    model = RandomForestRegressor(n_estimators=40, max_depth=12, random_state=42, n_jobs=-1)
    model.fit(X_train, y_train)

    preds = model.predict(X_test)
    r2 = float(r2_score(y_test, preds))
    mae = float(mean_absolute_error(y_test, preds))
    print(f"Holdout R^2: {r2:.4f} | MAE: {mae:.4f}")

    base_dir = os.path.dirname(__file__)
    model_path = os.path.join(base_dir, "pricing_model.joblib")
    meta_path = os.path.join(base_dir, "pricing_model_meta.json")

    joblib.dump(model, model_path)
    metadata = {
        "version": MODEL_VERSION,
        "algorithm": "RandomForestRegressor",
        "sklearn_version": sklearn.__version__,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "features": FEATURE_COLUMNS,
        "bounds": {"min_multiplier": 0.23, "max_multiplier": 2.0},
        "metrics": {"r2_holdout": round(r2, 4), "mae_holdout": round(mae, 4)},
        "samples": len(X),
    }
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)

    print(f"Saved model to {model_path} and metadata to {meta_path}")


if __name__ == "__main__":
    train_model()
