import numpy as np
import pytest

from familytrace.aircheck import DEFER, DURATION, LENGTH, LOCS, emissions, simulate, verify
from familytrace.building import PM, dwelling
from familytrace.interventions import test_bench as pulse


def test_delayed_source_does_not_add_mass():
    for share in DEFER:
        x = emissions(share)
        assert x.sum() == pytest.approx(DURATION)
        assert x[DURATION:].sum() == pytest.approx(DURATION * share)
    with pytest.raises(ValueError):
        emissions(-0.01)


def test_unchanged_reference_and_no_effect_from_closed_window_factor(building):
    house = dwelling(building.loads)
    old, _ = pulse(house, 2)
    actual, signal = simulate(house, False, 1, 0)
    np.testing.assert_allclose(signal, old[1 : LENGTH + 1, :, PM][:, LOCS], atol=1e-8)
    np.testing.assert_array_equal(actual, simulate(house, False, 4, 0)[0])
    assert not np.array_equal(signal, simulate(house, True, 1, 0)[1])
    verify()
