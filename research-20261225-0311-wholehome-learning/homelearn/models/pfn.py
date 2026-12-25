"""Local TabPFN v2. Cache frozen parameters only. All fitted preprocessing is per training prefix."""

from dataclasses import dataclass
from functools import cache

from homelearn.contracts import Kind
from homelearn.models.weights import V2
from homelearn.runtime import configure


@cache
def specs(kind):
    configure()
    import torch
    from tabpfn.base import ClassifierModelSpecs, RegressorModelSpecs, initialize_tabpfn_model

    torch.set_num_threads(1)
    classifier = kind == Kind.CLF
    model, config, criterion = initialize_tabpfn_model(
        V2[kind].checked(), "classifier" if classifier else "regressor", "fit_preprocessors"
    )
    model.eval()
    return (
        ClassifierModelSpecs(model, config)
        if classifier
        else RegressorModelSpecs(model, config, criterion)
    )


@dataclass(frozen=True)
class TabPFN:
    estimators: int = 4
    seed: int = 42

    def predict(self, x, y, query, kind):
        parameters = specs(kind)
        from tabpfn import TabPFNClassifier, TabPFNRegressor

        clf = kind == Kind.CLF
        module = TabPFNClassifier if clf else TabPFNRegressor
        model = module(
            model_path=parameters,
            n_estimators=self.estimators,
            random_state=self.seed,
            fit_mode="fit_preprocessors",
            device="cpu",
            n_jobs=1,
        )
        model.fit(x, y.astype(int) if clf else y)
        return model.predict_proba(query)[:, 1] if clf else model.predict(query)
