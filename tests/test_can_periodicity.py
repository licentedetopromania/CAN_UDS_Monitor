from types import SimpleNamespace

from can_module.can_intelligence import CANIntelligencePanel


def calculate(profile, min_samples=8):
    # Metoda nu folosește self; evităm inițializarea interfeței Qt.
    return CANIntelligencePanel._periodicity_metrics(
        None, profile, min_samples
    )


def test_constant_period_is_periodic():
    result = calculate({"intervals": [0.1] * 10})

    assert result["classification"] == "PERIODIC"
    assert result["period"] == 0.1
    assert result["jitter"] == 0
    assert result["stability"] == 100.0
    assert result["samples"] == 10


def test_low_jitter_is_periodic():
    intervals = [0.100, 0.101, 0.099, 0.102, 0.098,
                 0.100, 0.101, 0.099, 0.100, 0.102]

    result = calculate({"intervals": intervals})

    assert result["classification"] == "PERIODIC"
    assert result["period"] is not None
    assert result["jitter"] is not None
    assert result["stability"] >= 90.0


def test_irregular_period_is_unstable():
    intervals = [0.1, 0.1, 0.1, 0.1, 0.5, 0.5, 0.5, 0.5]

    result = calculate({"intervals": intervals})

    assert result["classification"] == "UNSTABLE"
    assert result["stability"] < 90.0


def test_insufficient_samples():
    result = calculate({"intervals": [0.1] * 7})

    assert result["classification"] == "INSUFFICIENT DATA"
    assert result["period"] is None
    assert result["jitter"] is None
    assert result["stability"] is None
    assert result["samples"] == 7


def test_invalid_and_zero_intervals_are_ignored():
    profile = SimpleNamespace(
        intervals=[0.1, 0, -0.2, "invalid", None, 0.1,
                   0.1, 0.1, 0.1, 0.1, 0.1, 0.1, float("nan")]
    )

    result = calculate(profile)

    assert result["classification"] == "PERIODIC"
    assert result["samples"] == 8
