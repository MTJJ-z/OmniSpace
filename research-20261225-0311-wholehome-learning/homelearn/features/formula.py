"""Small, auditable feature language. No Python, generated SQL, file paths, callbacks or hidden state."""

from dataclasses import asdict, dataclass

import numpy as np

from homelearn.features.catalog import VOCABULARY

OPS = ("diff", "distance", "above", "below", "product", "mean", "max", "min")
NUMBERS = (
    "0",
    "1",
    "12",
    "15",
    "16",
    "18",
    "20",
    "21",
    "22",
    "23",
    "24",
    "25",
    "26",
    "27",
    "28",
    "30",
    "40",
    "50",
    "55",
    "60",
    "65",
    "70",
)


@dataclass(frozen=True, slots=True)
class Formula:
    op: str
    left: str
    right: str

    def __post_init__(self):
        if self.op not in OPS or self.left not in VOCABULARY:
            raise ValueError("unapproved operation or operand")
        if self.right not in VOCABULARY and self.right not in NUMBERS:
            raise ValueError("unknown second operand")
        if self.right == self.left and self.op != "product":
            raise ValueError("degenerate formula")

    @property
    def name(self):
        return f"{self.op}({self.left},{self.right})"

    def compute(self, signals):
        a = signals[self.left]
        b = float(self.right) if self.right in NUMBERS else signals[self.right]
        match self.op:
            case "diff":
                return a - b
            case "distance":
                return np.abs(a - b)
            case "above":
                return np.maximum(a - b, 0)
            case "below":
                return np.maximum(b - a, 0)
            case "product":
                return a * b
            case "mean":
                return 0.5 * (a + b)
            case "max":
                return np.maximum(a, b)
            case "min":
                return np.minimum(a, b)
            case _:
                raise ValueError(self.op)


@dataclass(frozen=True)
class Recipe:
    fields: tuple[str, ...]
    derived: tuple[Formula, ...] = ()

    def __post_init__(self):
        if not self.fields or len(self.names) > 40 or not set(self.fields) <= VOCABULARY.keys():
            raise ValueError("unavailable or excessive signals")
        if len(set(self.names)) != len(self.names):
            raise ValueError("duplicate expression")

    @property
    def names(self):
        return (*self.fields, *(f.name for f in self.derived))

    def matrix(self, data):
        x = np.column_stack([*(data[k] for k in self.fields), *(f.compute(data) for f in self.derived)])
        if np.isinf(x).any():
            raise ValueError("infinite result")
        return x.astype(float)

    def dump(self):
        return {"fields": list(self.fields), "derived": [asdict(f) for f in self.derived]}

    @classmethod
    def load(cls, value):
        if set(value) != {"fields", "derived"}:
            raise ValueError("unexpected recipe fields")
        return cls(tuple(value["fields"]), tuple(Formula(**x) for x in value["derived"]))
