"""Train a Random Forest surrogate on ~2000 SWMM runs and evaluate against a 20% test set
and a nearest-neighbour baseline. Saves surrogate.joblib and surrogate_metrics.json.
"""
import json
import random
import time
from pathlib import Path
import joblib
import numpy as np
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
import model

DATA_DIR = Path(__file__).parent / "data"
MODEL_PATH = DATA_DIR / "surrogate.joblib"
METRICS_PATH = DATA_DIR / "surrogate_metrics.json"
N_SAMPLES = 2000


def main():
    _, nodes, pipes, _ = model.load_area()
    node_ids = sorted(nodes.keys())
    pipe_ids = list(pipes.keys())

    rng = random.Random(42)
    X_list = []
    y_list = []

    t0 = time.perf_counter()
    for i in range(N_SAMPLES):
        rain = rng.randint(0, 150)
        tide = round(rng.uniform(0.0, 5.0), 2)
        blockage = rng.randint(0, 100)
        blocks = {pid: blockage for pid in pipe_ids} if blockage > 0 else {}
        flood = model.run(rain, tide, blocks)
        X_list.append([rain, tide, blockage])
        y_list.append([flood[nid] for nid in node_ids])
        if (i + 1) % 500 == 0:
            print(f"Generated {i + 1}/{N_SAMPLES} SWMM runs ({time.perf_counter() - t0:.1f}s)...")

    X = np.array(X_list, dtype=np.float32)
    y = np.array(y_list, dtype=np.float32)
    gen_s = round(time.perf_counter() - t0, 1)

    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

    rf = RandomForestRegressor(n_estimators=80, min_samples_leaf=2, random_state=42, n_jobs=-1)
    rf.fit(X_train, y_train)
    rf_pred = rf.predict(X_test)

    knn = make_pipeline(StandardScaler(), KNeighborsRegressor(n_neighbors=3))
    knn.fit(X_train, y_train)
    knn_pred = knn.predict(X_test)

    y_test_tot = y_test.sum(axis=1)
    rf_tot = rf_pred.sum(axis=1)
    knn_tot = knn_pred.sum(axis=1)

    rf_j_mae = float(np.mean(np.abs(y_test - rf_pred)))
    knn_j_mae = float(np.mean(np.abs(y_test - knn_pred)))

    # Per-junction R2 (for junctions with non-zero variance in test set)
    active_cols = [j for j in range(y_test.shape[1]) if np.var(y_test[:, j]) > 1e-6]
    rf_j_r2 = float(np.mean([r2_score(y_test[:, j], rf_pred[:, j]) for j in active_cols]))
    knn_j_r2 = float(np.mean([r2_score(y_test[:, j], knn_pred[:, j]) for j in active_cols]))

    errors = np.abs(y_test_tot - rf_tot)
    worst_idx = np.argsort(errors)[::-1][:5]
    worst_cases = [
        {
            "rain": int(X_test[idx, 0]),
            "tide": float(round(float(X_test[idx, 1]), 2)),
            "blockage": int(X_test[idx, 2]),
            "actual_total": round(float(y_test_tot[idx]), 1),
            "pred_total": round(float(rf_tot[idx]), 1),
            "abs_error": round(float(errors[idx]), 1),
        }
        for idx in worst_idx
    ]

    metrics = {
        "n_samples": N_SAMPLES,
        "train_samples": int(len(X_train)),
        "test_samples": int(len(X_test)),
        "generation_seconds": gen_s,
        "random_forest": {
            "total_mae": round(float(mean_absolute_error(y_test_tot, rf_tot)), 2),
            "total_r2": round(float(r2_score(y_test_tot, rf_tot)), 4),
            "junction_mae": round(rf_j_mae, 2),
            "junction_r2": round(rf_j_r2, 4),
        },
        "nearest_neighbour_baseline": {
            "total_mae": round(float(mean_absolute_error(y_test_tot, knn_tot)), 2),
            "total_r2": round(float(r2_score(y_test_tot, knn_tot)), 4),
            "junction_mae": round(knn_j_mae, 2),
            "junction_r2": round(knn_j_r2, 4),
        },
        "worst_cases": worst_cases,
    }

    joblib.dump({"model": rf, "node_ids": node_ids}, MODEL_PATH, compress=3)
    size_mb = round(MODEL_PATH.stat().st_size / (1024 * 1024), 2)
    metrics["model_size_mb"] = size_mb
    METRICS_PATH.write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    print("\n=== Surrogate Evaluation (20% Hold-out Test Set) ===")
    print(f"Random Forest       -> Total MAE: {metrics['random_forest']['total_mae']} m3, R2: {metrics['random_forest']['total_r2']}")
    print(f"                    -> Per-junction MAE: {metrics['random_forest']['junction_mae']} m3, R2: {metrics['random_forest']['junction_r2']}")
    print(f"Nearest-Neighbour   -> Total MAE: {metrics['nearest_neighbour_baseline']['total_mae']} m3, R2: {metrics['nearest_neighbour_baseline']['total_r2']}")
    print(f"                    -> Per-junction MAE: {metrics['nearest_neighbour_baseline']['junction_mae']} m3, R2: {metrics['nearest_neighbour_baseline']['junction_r2']}")
    print("Worst 5 test cases:")
    for wc in worst_cases:
        print(f"  {wc}")
    print(f"Saved {MODEL_PATH} ({size_mb} MB) and {METRICS_PATH}")


if __name__ == "__main__":
    main()
