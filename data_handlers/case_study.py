"""Pure helpers for historical case-study verification.

Kept separate from the command-line scripts so the arithmetic and contingency
scores can be regression-tested without downloading GRIB or CHIRPS data.
"""

from __future__ import annotations

import math

import numpy as np

MISSING = -9999.0


def _valid(values: np.ndarray) -> np.ndarray:
    return np.isfinite(values) & (values != MISSING)


def subtract_accumulations(
    newer: np.ndarray, older: np.ndarray, missing: float = MISSING
) -> np.ndarray:
    """Return newer - older for cumulative fields; invalid cells become NaN."""
    newer_array = np.asarray(newer, dtype=np.float64)
    older_array = np.asarray(older, dtype=np.float64)
    if newer_array.shape != older_array.shape:
        raise ValueError(
            f"Accumulation shapes differ: {newer_array.shape} vs {older_array.shape}"
        )
    valid = (
        np.isfinite(newer_array)
        & np.isfinite(older_array)
        & (newer_array != missing)
        & (older_array != missing)
    )
    result = np.full(newer_array.shape, np.nan, dtype=np.float64)
    result[valid] = newer_array[valid] - older_array[valid]
    return result


def continuous_scores(forecast: np.ndarray, observed: np.ndarray) -> dict:
    """MAE, RMSE, bias (forecast - observed), and Pearson correlation."""
    forecast_array = np.asarray(forecast, dtype=np.float64).ravel()
    observed_array = np.asarray(observed, dtype=np.float64).ravel()
    if forecast_array.shape != observed_array.shape:
        raise ValueError("Forecast and observed arrays must have the same shape")
    valid = _valid(forecast_array) & _valid(observed_array)
    forecast_valid = forecast_array[valid]
    observed_valid = observed_array[valid]
    n = int(valid.sum())
    if n == 0:
        return {
            "n": 0,
            "mae": None,
            "rmse": None,
            "bias": None,
            "correlation": None,
        }
    error = forecast_valid - observed_valid
    correlation = None
    if n >= 2 and np.std(forecast_valid) > 0 and np.std(observed_valid) > 0:
        correlation = float(np.corrcoef(forecast_valid, observed_valid)[0, 1])
    return {
        "n": n,
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(math.sqrt(np.mean(error**2))),
        "bias": float(np.mean(error)),
        "correlation": correlation,
    }


def contingency_scores(
    forecast: np.ndarray,
    observed: np.ndarray,
    thresholds: tuple[float, ...] = (1.0, 10.0, 25.0, 50.0),
) -> dict[str, dict]:
    """Threshold contingency table, POD, FAR and CSI at each threshold."""
    forecast_array = np.asarray(forecast, dtype=np.float64).ravel()
    observed_array = np.asarray(observed, dtype=np.float64).ravel()
    if forecast_array.shape != observed_array.shape:
        raise ValueError("Forecast and observed arrays must have the same shape")
    valid = _valid(forecast_array) & _valid(observed_array)
    forecast_valid = forecast_array[valid]
    observed_valid = observed_array[valid]

    results: dict[str, dict] = {}
    for threshold in thresholds:
        forecast_event = forecast_valid >= threshold
        observed_event = observed_valid >= threshold
        hits = int(np.sum(forecast_event & observed_event))
        misses = int(np.sum(~forecast_event & observed_event))
        false_alarms = int(np.sum(forecast_event & ~observed_event))
        correct_negatives = int(np.sum(~forecast_event & ~observed_event))
        pod = hits / (hits + misses) if (hits + misses) else None
        far = false_alarms / (hits + false_alarms) if (hits + false_alarms) else None
        csi = (
            hits / (hits + misses + false_alarms)
            if (hits + misses + false_alarms)
            else None
        )
        results[f"{threshold:g}"] = {
            "threshold_mm": float(threshold),
            "hits": hits,
            "misses": misses,
            "false_alarms": false_alarms,
            "correct_negatives": correct_negatives,
            "pod": pod,
            "far": far,
            "csi": csi,
        }
    return results
