import pytest

from familytrace.building import solve
from familytrace.cohort import cases
from familytrace.devices import appliances
from familytrace.life import check_life, lives
from familytrace.sensors import observe


@pytest.fixture(scope="session")
def building():
    data = lives(cases("development")[0])
    check_life(data)
    return solve(appliances(data))


@pytest.fixture(scope="session")
def seen(building):
    return observe(building)
