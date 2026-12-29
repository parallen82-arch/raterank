import numpy as np
import pandas as pd
from scripts.build_scores import score_pair_from_log_series


def test_sign_symmetry():
    idx = pd.date_range("2020-01-01", periods=300, freq="W-FRI")
    rng = np.random.default_rng(42)
    log_s = pd.Series(np.cumsum(rng.normal(0, 0.01, size=len(idx))), index=idx)

    score_ab, breakdown_ab = score_pair_from_log_series(log_s)
    score_ba, breakdown_ba = score_pair_from_log_series(-log_s)

    assert abs(score_ab + score_ba) < 1e-6
    for k in breakdown_ab:
        assert abs(breakdown_ab[k] + breakdown_ba[k]) < 1e-6


def test_pegged_currency_no_crash():
    idx = pd.date_range("2020-01-01", periods=300, freq="W-FRI")
    flat_log_s = pd.Series(np.zeros(len(idx)), index=idx)
    score, _ = score_pair_from_log_series(flat_log_s)
    assert score == 0.0
