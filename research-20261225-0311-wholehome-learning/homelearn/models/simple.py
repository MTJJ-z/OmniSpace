"""Interchangeable, deterministic baselines. All transformations are fit on the prefix only."""

from dataclasses import dataclass

import numpy as np
from scipy.special import expit

from homelearn.contracts import Kind


def normalize(x, query):
    mean = x.mean(axis=0)
    sd = x.std(axis=0)
    sd = np.where(sd > 1e-8, sd, 1.0)
    return (x - mean) / sd, (query - mean) / sd


@dataclass(frozen=True)
class Statistic:
    name: str

    def predict(self, x, y, query, kind):
        match self.name:
            case "last":
                point = y[-1]
            case "median":
                point = np.median(y)
            case "mode":
                # Favor the most recent observation when several values tie.
                values, first, counts = np.unique(y[::-1], return_index=True, return_counts=True)
                point = values[np.where(counts == counts.max(), first, len(y)).argmin()]
            case "decay":
                point = np.average(y, weights=0.5 ** (np.arange(len(y))[::-1] / 6))
            case "mean":
                point = np.mean(y)
            case _:
                raise ValueError(self.name)
        return np.full(len(query), point, dtype=float)


class Neighbors:
    def predict(self, x, y, query, kind):
        train, test = normalize(x, query)
        distance = np.linalg.norm(train[None, :, :] - test[:, None, :], axis=2)
        ids = np.argsort(distance, axis=1, kind="stable")[:, : min(5, len(y))]
        return np.mean(y[ids], axis=1)


@dataclass(frozen=True)
class Linear:
    alpha: float = 3.0

    def predict(self, x, y, query, kind):
        train, test = normalize(x, query)
        if kind == Kind.REG:
            w = np.linalg.solve(
                train.T @ train + self.alpha * np.eye(train.shape[1]), train.T @ (y - y.mean())
            )
            return y.mean() + test @ w
        # Newton iterations optimize logistic loss with an unpenalized intercept.
        train = np.column_stack((np.ones(len(train)), train))
        reg = np.diag(np.r_[0.0, np.full(x.shape[1], self.alpha)])
        w = np.zeros(train.shape[1])
        for _ in range(24):
            p = expit(train @ w)
            gradient = train.T @ (p - y) + reg @ w
            curvature = train.T @ ((p * (1 - p))[:, None] * train) + reg
            step = np.linalg.solve(curvature + 1e-10 * np.eye(len(w)), gradient)
            w -= step
            if np.max(np.abs(step)) < 1e-7:
                break
        return expit(w[0] + test @ w[1:])


@dataclass(frozen=True)
class Sklearn:
    name: str
    seed: int = 42

    def predict(self, x, y, query, kind):
        from sklearn import ensemble, neural_network, tree

        clf = kind == Kind.CLF
        match self.name:
            case "tree":
                factory = tree.DecisionTreeClassifier if clf else tree.DecisionTreeRegressor
                model = factory(max_depth=4, min_samples_leaf=2, random_state=self.seed)
            case "forest":
                factory = ensemble.RandomForestClassifier if clf else ensemble.RandomForestRegressor
                model = factory(
                    n_estimators=24, max_depth=5, min_samples_leaf=2, n_jobs=1, random_state=self.seed
                )
            case "boost":
                factory = (
                    ensemble.GradientBoostingClassifier if clf else ensemble.GradientBoostingRegressor
                )
                model = factory(
                    n_estimators=18,
                    max_depth=2,
                    min_samples_leaf=2,
                    learning_rate=0.09,
                    random_state=self.seed,
                )
            case "mlp":
                factory = neural_network.MLPClassifier if clf else neural_network.MLPRegressor
                model = factory(
                    hidden_layer_sizes=(10,),
                    activation="tanh",
                    alpha=1.0,
                    solver="lbfgs",
                    max_iter=600,
                    random_state=self.seed,
                )
                x, query = normalize(x, query)
                if not clf:
                    mean, sd = y.mean(), y.std()
                    return model.fit(x, (y - mean) / sd).predict(query) * sd + mean
            case _:
                raise ValueError(self.name)
        model.fit(x, y.astype(int) if clf else y)
        return model.predict_proba(query)[:, 1] if clf else model.predict(query)
