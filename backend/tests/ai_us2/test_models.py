import numpy as np
import pandas as pd

from backend.ai_us2.baselines import fit_baselines
from backend.ai_us2.models import ModelBundle, train_model_bundle


class _FakeQuantileModel:
    def __init__(self, values) -> None:
        self.values = values

    def predict(self, frame):
        return np.repeat([self.values], len(frame), axis=0)


class _FakeClassifier:
    def predict_proba(self, frame):
        return np.repeat([[0.2, 0.8]], len(frame), axis=0)


def _training_frame(n: int = 400) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    workload = rng.uniform(0, 60, n)
    self_delay = rng.uniform(0, 20, n)
    mobility = rng.choice(["FAST", "NORMAL", "SLOW"], n)
    mobility_penalty = pd.Series(mobility).map({"FAST": 0.0, "NORMAL": 2.0, "SLOW": 6.0}).to_numpy()
    return pd.DataFrame({
        "workload_ahead_min": workload,
        "active_server_count": rng.integers(1, 3, n),
        "mobility_band": mobility,
        "readiness_state": rng.choice(["READY_IN_QUEUE", "RETURNING", "TEMPORARILY_UNAVAILABLE"], n),
        "explicit_return_delay_min": self_delay,
        "service_group_count": rng.integers(1, 5, n),
        "expected_work_units": rng.uniform(1, 8, n),
        "incident_regime": rng.choice(["NORMAL", "PEAK_LOAD"], n),
        "queue_wait_if_ready_min": workload / 1.5 + rng.normal(0, 2, n),
        "patient_ready_delay_min": self_delay + mobility_penalty + rng.normal(0, 1, n),
        "ready_when_called": (self_delay + mobility_penalty < 12).astype(int),
        "label_available": True,
    })


def test_baseline_and_model_return_required_outputs(tmp_path) -> None:
    frame = _training_frame()
    train = frame.iloc[:300]
    calibration = frame.iloc[300:350]
    validation = frame.iloc[350:]
    baseline = fit_baselines(train)
    assert baseline.predict_wait(validation).shape[0] == 50
    bundle = train_model_bundle(train, calibration, preset="fast", feature_groups={"behavior", "complexity", "projected_load"}, artifact_dir=tmp_path)
    pred = bundle.predict(validation)
    assert {"wait_p10", "wait_p50", "wait_p90", "ready_delay_p10", "ready_delay_p50", "ready_delay_p90", "ready_probability"}.issubset(pred.columns)
    assert (pred["wait_p10"] <= pred["wait_p50"]).all()
    assert (pred["wait_p50"] <= pred["wait_p90"]).all()
    assert pred["ready_probability"].between(0, 1).all()


def test_latent_and_identifier_columns_are_never_features(tmp_path) -> None:
    frame = _training_frame()
    frame["synthetic_pathway_profile"] = "SECRET"
    frame["patient_name"] = "Do not use"
    bundle = train_model_bundle(frame.iloc[:300], frame.iloc[300:350], preset="fast", feature_groups={"behavior", "complexity"}, artifact_dir=tmp_path)
    assert "synthetic_pathway_profile" not in bundle.feature_names
    assert "patient_name" not in bundle.feature_names


def test_catboost_predictions_apply_calibration_offsets() -> None:
    bundle = ModelBundle(
        feature_names=["workload_ahead_min"],
        wait_offsets={"p10": -1.0, "p50": 2.0, "p90": 5.0},
        ready_offsets={"p10": -0.5, "p50": 1.0, "p90": 3.0},
        wait_model=_FakeQuantileModel([10.0, 12.0, 15.0]),
        ready_delay_model=_FakeQuantileModel([2.0, 4.0, 6.0]),
        ready_classifier=_FakeClassifier(),
        model_family="catboost_multi_quantile",
    )

    pred = bundle.predict(pd.DataFrame({"workload_ahead_min": [1.0]}))

    assert pred.loc[0, "wait_p10"] == 9.0
    assert pred.loc[0, "wait_p50"] == 14.0
    assert pred.loc[0, "wait_p90"] == 20.0
    assert pred.loc[0, "ready_delay_p10"] == 1.5
    assert pred.loc[0, "ready_delay_p50"] == 5.0
    assert pred.loc[0, "ready_delay_p90"] == 9.0
