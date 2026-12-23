"""One causal review slot in every seven-night evaluation block. No notifications."""

from __future__ import annotations

import numpy as np

DAYS = 7


def continuation(scores):
    """V(k) based on calibration scores only, under a working IID assumption."""
    p = np.asarray(scores, dtype=float)
    if not len(p) or not np.all(np.isfinite(p) & (p >= 0) & (p <= 1)):
        raise ValueError("需要有效的校准估计")
    future = [0.0]
    for _ in range(1, DAYS):
        future.append(float(np.mean(np.maximum(p, future[-1]))))
    return future


def take(score, remaining, used, prices):
    """Online step. There is no access to the rest of the current week."""
    if not 0 <= remaining < DAYS or len(prices) != DAYS or not 0 <= score <= 1:
        raise ValueError("无效的复核条件")
    return not used and score + 1e-12 >= prices[remaining]


def select(scores, home, day, prices):
    """The simulator schedules a row every day even with an unknown outcome."""
    if not (len(scores) == len(home) == len(day)):
        raise ValueError("输入未对齐")
    starts, last, taken = {}, {}, set()
    reviewed = np.zeros(len(home), bool)
    blocks = set()
    for i, (s, h, t) in enumerate(zip(scores, home, day, strict=True)):
        if h in last and t != last[h] + 1:
            raise ValueError("每户的复核输入须按连续日期排列")
        last[h] = t
        offset = int(t - starts.setdefault(h, t))
        block = (int(h), offset // DAYS)
        blocks.add(block)
        if take(s, DAYS - 1 - offset % DAYS, block in taken, prices):
            reviewed[i] = True
            taken.add(block)
    if any((last[h] - t + 1) % DAYS for h, t in starts.items()) or taken != blocks:
        raise ValueError("固定额度只评价完整的周")
    return reviewed
