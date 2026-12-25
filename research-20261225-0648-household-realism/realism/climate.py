"""Monthly station normals, with synthetic weather innovations and room transfer."""

import numpy as np
from homelearn.contracts import DAY
from homelearn.world.calendar import Context, lagged, weather
from homelearn.world.house import Profile, stream

# JMA ClimatView monthly air temperature, °C. See REFERENCES.md for station URLs.
NORMALS = {
    "57494": [4.2, 7.0, 11.6, 17.9, 22.7, 26.3, 29.3, 28.7, 24.2, 18.4, 12.1, 6.2],
    "58362": [5.0, 6.5, 10.3, 15.7, 20.9, 24.4, 28.8, 28.5, 24.8, 19.7, 13.9, 7.5],
    "57516": [8.2, 10.5, 15.0, 19.5, 22.9, 25.6, 29.4, 29.5, 24.6, 19.2, 14.6, 9.5],
}
MONTH_ENDS = np.cumsum([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])


def station(seed: int) -> str:
    return str(stream(seed, "station").choice(list(NORMALS)))


def month(doy):
    return np.searchsorted(MONTH_ENDS, doy, side="right") + 1


def climate(c: Context, p: Profile, seed: int, shuffle: bool = False):
    weather(c, p, seed, False)
    rng = stream(seed, "blocks")
    doy = c["day_of_year"][::DAY]
    centers = (MONTH_ENDS + np.r_[0, MONTH_ENDS[:-1]] - 1) / 2
    annual = np.interp(doy, centers, NORMALS[station(seed)], period=365)
    # Keep the original cloud/rain/diurnal innovations, remove its annual sinusoid.
    innovation = c["temp"] - p.center - p.amplitude * c["season"]
    c.data["temp"] = annual[c.day] + innovation + rng.normal(0, 0.5)
    if shuffle:
        # Exogenous ablation only. Shuffle WHOLE weather days together within month.
        order = np.arange(len(doy))
        for m in range(1, 13):
            i = np.flatnonzero(month(doy) == m)
            order[i] = rng.permutation(i)
        for key in ("temp", "rh", "rain", "wind", "sun", "pm", "pressure"):
            c.data[key] = c[key].reshape(-1, DAY)[order].ravel()


def thermal_mass(c, p, s):
    outside = c["temp"]
    # Delay the shell response by hours, while retaining the per-room internal gains.
    base = np.maximum(12 + 0.12 * outside, 21.5 + 0.73 * (outside - 18))
    fast = lagged(base, p.inertia, 22)
    old = 0.83 * fast + 0.17 * lagged(fast, 0.992, 22)
    slow = lagged(0.78 * outside + 6.6, (1 + p.inertia) / 2, float(outside[0]) * 0.78 + 6.6)
    core = 0.35 * fast + 0.65 * lagged(slow, 0.992, slow[0])
    for room in c.rooms:
        signal = room + ".air."
        s.values[signal + "temp"] += (core - old) * (0.38 if room == "balcony" else 1)
        s.values[signal + "wall"] = lagged(s[signal + "temp"], 0.968).astype("f4")
