from tools.driver.scenarios import FEATURE_IDS, SCENARIOS

EXPECTED_FEATURE_IDS = (
    "F-01",
    "F-02",
    "F-03",
    "F-04",
    "F-15",
    "F-05",
    "F-06",
    "F-07",
    "F-08",
    "F-09",
    "F-10",
)


def test_driver_registry_covers_every_v1_feature() -> None:
    assert FEATURE_IDS == EXPECTED_FEATURE_IDS
    assert set(SCENARIOS) == set(EXPECTED_FEATURE_IDS)


def test_every_registered_scenario_is_callable() -> None:
    for feature_id in FEATURE_IDS:
        assert callable(SCENARIOS[feature_id])
