import numpy as np
import pytest

from homelearn.contracts import Kind
from homelearn.models.registry import MODELS, impute, run
from homelearn.models.weights import STORAGE, V2
from homelearn.runtime import configure

configure()


@pytest.mark.parametrize("kind", list(Kind))
def test_registry_with_constant_and_missing_inputs(kind):
    x = np.array([[np.nan, 2], [4, 1], [2, 4], [np.nan, 3]], float)
    q = np.array([[np.nan, 0], [80, 1]], float)
    a, b = impute(x, q)
    assert a[0, 0] == 3 and b[0, 0] == 3 and np.isnan(q[0, 0])
    for name in MODELS:
        result = run(name, x, np.ones(len(x)), q, kind)
        np.testing.assert_equal(result.values, np.ones(len(q)))
        if name == "tabpfn":
            assert result.fallback == "one_label"
            continue
        result = run(name, x, [1.0, 0.0, 0.0, 1.0], q, kind)
        assert np.isfinite(result.values).all()
        if kind == Kind.CLF:
            assert ((result.values >= 0) & (result.values <= 1)).all()
    assert run("tabpfn", x * 0, [0, 1, 1, 0], q, kind).fallback == "no_variation"
    assert run("tabpfn", x[:2], [0, 1], q, kind).fallback == "too_short"


@pytest.mark.weights
@pytest.mark.parametrize("kind", list(Kind))
def test_pinned_model_isolated_across_households_and_queries(kind):
    if not (STORAGE / V2[kind].file).is_file():
        pytest.skip("download the pinned weights to enable integration tests")
    rng = np.random.default_rng(567)
    x = rng.normal(size=(15, 5))
    y = np.arange(len(x)) % 2 if kind == Kind.CLF else rng.integers(22, 26, size=len(x))
    query = rng.normal(size=(6, 5))
    arr = run("tabpfn", x, y, query, kind)
    assert not arr.fallback
    run("tabpfn", x[:5] * 9, y[:5], query[:3], kind)
    one = run("tabpfn", x, y, query[:1], kind).values
    np.testing.assert_allclose(one, arr.values[:1], atol=4e-5)
    # A fresh, independent public estimator guards the cached-parameter adapter.
    from tabpfn import TabPFNClassifier, TabPFNRegressor

    reference = (TabPFNClassifier if kind == Kind.CLF else TabPFNRegressor)(
        model_path=V2[kind].checked(), device="cpu", random_state=42, n_estimators=4, n_jobs=1
    ).fit(x, y)
    expected = reference.predict_proba(query)[:, 1] if kind == Kind.CLF else reference.predict(query)
    np.testing.assert_allclose(arr.values, expected, atol=2e-5)
    assert 6_000_000 < sum(w.numel() for w in reference.model_.parameters()) < 13_000_000


def test_registry_invalid():
    with pytest.raises(ValueError):
        run("mean", [[1]], [3], [[1]], Kind.CLF)
    with pytest.raises(ValueError):
        run("mean", [[1]], [1], [[1, 2]], Kind.REG)
    with pytest.raises(KeyError):
        run("fake", [[1]], [1], [[1]], Kind.REG)
