import numpy as np

from familytrace.environment import CHANNELS, prior, qualifies
from familytrace.sensors import DTYPE
from familytrace.thermoreport import verify


def test_temperatures_must_precede_even_the_earliest_matching_start():
    events = np.array([(300, 0, 10000, 25.5), (2880, 0, 2750, 27.8), (2995, 0, 2800, 28.5)], dtype=DTYPE)
    assert prior(events, 3000) == 25.5
    assert prior(events[:1], 3001) is None
    assert prior(events, 3001) == 27.8
    assert prior(events, 3100) == 27.8
    assert prior(events, 420) is None


def test_similar_readings_do_not_imply_known_conditions_when_one_day_is_missing():
    inputs = {CHANNELS[0]: [26, 26, 27, 27, 28], CHANNELS[1]: [24, 27, 25, 28, 24]}
    s = slice(0, 5)
    assert qualifies(inputs, s, "indoor_outdoor")
    inputs[CHANNELS[1]][0] = None
    assert not qualifies(inputs, s, "indoor_outdoor")
    assert qualifies(inputs, s, "indoor")
    assert qualifies({}, s, "clock")
    assert not qualifies({}, s, "indoor")


def test_temperature_evidence():
    verify()
