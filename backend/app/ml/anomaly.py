"""Anomaly scoring for water distribution readings.

The primary model is Isolation Forest. A transparent z-score fallback is used when
there is not enough history to train a reliable model.
"""

from __future__ import annotations

import math
from datetime import datetime

import numpy as np
from sklearn.ensemble import IsolationForest

from ..models import SensorReading


def _feature_matrix(readings: list[SensorReading], default_interval_minutes: float = 60.0) -> np.ndarray:
    rows: list[list[float]] = []
    previous: SensorReading | None = None
    for reading in readings:
        flow_in = reading.flow_in_lpm or 0.0
        flow_out = reading.flow_out_lpm or 0.0
        pressure = reading.pressure_bar or 0.0

        vin = reading.volume_in_liters
        vout = reading.volume_out_liters
        if vin is None and reading.flow_in_lpm is not None:
            minutes = default_interval_minutes
            if previous and previous.recorded_at and reading.recorded_at:
                delta = (reading.recorded_at - previous.recorded_at).total_seconds() / 60
                if 0 < delta <= 24 * 60:
                    minutes = delta
            vin = flow_in * minutes
        if vout is None and reading.flow_out_lpm is not None:
            minutes = default_interval_minutes
            if previous and previous.recorded_at and reading.recorded_at:
                delta = (reading.recorded_at - previous.recorded_at).total_seconds() / 60
                if 0 < delta <= 24 * 60:
                    minutes = delta
            vout = flow_out * minutes

        loss_pct = ((vin - vout) / vin * 100) if vin and vin > 0 else 0.0
        hour = reading.recorded_at.hour if isinstance(reading.recorded_at, datetime) else 0
        angle = 2 * math.pi * hour / 24

        rows.append(
            [
                flow_in,
                flow_out,
                loss_pct,
                pressure,
                math.sin(angle),
                math.cos(angle),
            ]
        )
        previous = reading

    return np.asarray(rows, dtype=float)


def _zscore_scores(matrix: np.ndarray) -> list[float]:
    if matrix.size == 0:
        return []
    mean = matrix.mean(axis=0)
    std = matrix.std(axis=0)
    std[std < 1e-9] = 1.0
    z = np.abs((matrix - mean) / std)
    per_row = z.max(axis=1) / 3.0
    return [float(min(1.0, max(0.0, value))) for value in per_row]


def anomaly_scores(
    readings: list[SensorReading], default_interval_minutes: float = 60.0
) -> tuple[list[float], str]:
    """Return normalized anomaly scores (0..1) and the scoring method name."""
    if not readings:
        return [], "none"

    matrix = _feature_matrix(readings, default_interval_minutes)
    matrix = np.nan_to_num(matrix, nan=0.0, posinf=0.0, neginf=0.0)

    if len(readings) < 12:
        return _zscore_scores(matrix), "statistical-zscore"

    try:
        model = IsolationForest(
            n_estimators=120,
            contamination="auto",
            random_state=42,
            n_jobs=1,
        )
        model.fit(matrix)
        raw = -model.score_samples(matrix)
        low, high = float(raw.min()), float(raw.max())
        if high - low < 1e-9:
            scores = [0.5] * len(readings)
        else:
            scores = [(float(value) - low) / (high - low) for value in raw]
        return scores, "isolation-forest"
    except Exception:  # pragma: no cover - defensive fallback for unusual data
        return _zscore_scores(matrix), "statistical-zscore"
