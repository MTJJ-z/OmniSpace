"""Batch evaluation of exported models; only the selected branch is scored as observed."""

import numpy as np

from omni.light import COPY
from omni.series import NAMES, REGRESSION, REVISION, TASKS

from .metrics import STATE_COUNT
from .views import calibrate, flatten, view_of


def _forest(trees, x):
    rows = np.arange(len(x))
    z = np.zeros(len(x))
    for tree in trees:
        spec = np.asarray(tree)
        feature, _, left, right = spec[:, :4].astype(int).T
        nodes = np.zeros(len(rows), int)
        for _ in range(len(tree)):
            branch = left[nodes] != right[nodes]
            if not branch.any():
                break
            follow = np.where(x[rows, feature[nodes]] <= spec[nodes, 1], left[nodes], right[nodes])
            nodes = np.where(branch, follow, nodes)
        else:
            raise ValueError("树结构缺少叶节点")
        z += spec[nodes, 4]
    return z


def fast_light(model, x, action, drop):
    name = model["format"]
    features = {}
    output = []
    for k in TASKS:
        spec = model["heads"][k]
        p = np.full(len(x), spec["bias"], float)
        if name == "persist" and k in COPY and COPY[k] not in drop:
            present = x[:, -1, NAMES.index(COPY[k])]
            p = np.where(present[:, 1] > 0, present[:, 0] > 0, p)
        if "linear" in spec or "trees" in spec:
            view = view_of(k)
            if view not in features:
                features[view] = flatten(
                    x, action, strategy="summary" if "trees" in spec else name, view=view, drop=drop
                ).astype(np.float64)
            design = features[view]
            if "linear" in spec:
                p += design @ spec["linear"]
            elif "grid" in spec:
                grid = np.array(spec["grid"])
                lo = np.zeros(len(x), int)
                hi = np.full(len(x), len(grid))
                while (lo < hi).any():
                    mid = (lo + hi) // 2
                    z = p + _forest(
                        spec["trees"], np.column_stack([design, grid[mid.clip(0, len(grid) - 1)]])
                    )
                    more = (lo < hi) & (z >= 0)
                    hi = np.where((lo < hi) & ~more, mid, hi)
                    lo = np.where(more, mid + 1, lo)
                p = lo / len(grid)
            else:
                p += _forest(spec["trees"], design)
            p = np.clip(p, 0, 1) if k in REGRESSION else 1 / (1 + np.exp(-np.clip(p, -40, 40)))
        output.append(p)
    return np.column_stack(output)


class Predictor:
    def __init__(self, spec):
        if spec["feature_version"] != REVISION or tuple(spec["tasks"]) != TASKS:
            raise ValueError("模型或数据约定不匹配")
        self.spec = spec
        self.net = None
        if spec["format"] == "graph-v1":
            import torch

            from .network import Forecast

            torch.set_num_threads(1)
            self.net = Forecast.restore(spec)

    def __call__(self, x, action, mode="calibrated", *, drop=(), edge_drop=(), monitor=None):
        if self.net is not None:
            p = self.net.predict(x, action, drop=drop, edge_drop=edge_drop, monitor=monitor)
        else:
            if edge_drop or monitor is not None:
                raise ValueError("非图模型")
            p = fast_light(self.spec, x, action, drop)
        if mode == "calibrated":
            p = calibrate(p, self.spec["calibration"])
        elif mode != "raw":
            raise ValueError("未知校准方式")
        if p[:, :STATE_COUNT].shape != (len(x), STATE_COUNT) or not np.isfinite(p).all():
            raise ValueError("预测异常")
        return p
