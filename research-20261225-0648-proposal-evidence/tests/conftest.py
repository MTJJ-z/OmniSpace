from proposal import RUNS


def pytest_configure(config):
    RUNS.mkdir(exist_ok=True)
    if config.option.basetemp is None:
        config.option.basetemp = str(RUNS / "test-temp")
