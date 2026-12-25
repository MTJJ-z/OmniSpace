"""Post hoc receipt-age sensitivity after the unmatched case. Never changes the detector in chains.py."""

import numpy as np
import pandas as pd
from homelearn.runtime import read, save, signature

from .chains import paired_matches, sequence
from .cohort import cases
from .devices import appliances
from .life import lives
from .replay import EVIDENCE, GROUPS, check_version, checksum, csv
from .run import PRIVATE, files, location
from .visibility import delivered, interrupted

WINDOWS = (5, 15, 25, 42, 45, 60, 120)


def candidate_age(bell, door, stove, power):
    ages = np.full(len(bell), np.inf)
    for i, t in enumerate(bell):
        j = stove.searchsorted(t, side="right") - 1
        if j < 0 or power[j] < 650:
            continue
        end = stove.searchsorted(t + 13 * 60, side="right")
        # Hold the pre-bell reading fixed at the bell for the sequence test, then test its original age.
        view = stove[j:end].copy()
        view[0] = t
        if sequence(bell[i : i + 1], door, view, power[j:end], 60)[0]:
            ages[i] = (t - stove[j]) / 60.0
    return ages


def evaluate(case, info):
    obs = delivered(case)
    if obs is None:
        raise ValueError("missing channels")
    b = obs["bell"]
    age = candidate_age(b, obs["door"], obs["stove"], obs["power"])
    if not np.array_equal(b[age <= 25], obs["reports"]):
        raise ValueError("baseline detector drift")
    rings, signal, owner = interrupted(appliances(lives(case)))
    if int(signal.sum()) != info["chain"]:
        raise ValueError("anchor mismatch")
    truth = rings[signal] * 60
    actual = rings[owner] * 60
    data = []
    for minutes in WINDOWS:
        found = b[age <= minutes]
        detected = paired_matches(truth, found, 120)
        if minutes == 25 and detected != info["matched_chain"]:
            raise ValueError("event association drift")
        data.append(
            dict(
                panel=case.group,
                window=minutes,
                homes=1,
                chains=len(truth),
                matched=detected,
                reports=len(found),
                other=len(found) - detected,
                actors=len(actual),
                actor_matches=paired_matches(actual, found, 120),
            )
        )
    return data


def main():
    version = check_version()
    rows = []
    parents = {}
    for group in GROUPS:
        m = read(PRIVATE / group / "complete.json")
        parents[group] = signature(m["households"])
        for c in cases(group):
            x = read(location(c)[0] / "result.json")["summaries"]["new"]
            if x["trio"]:
                rows.extend(evaluate(c, x))
        print(group, "complete", flush=True)
    frame = pd.DataFrame(rows).groupby(["panel", "window"], as_index=False, sort=True).sum()
    frame["match_pct"] = 100 * frame.matched / frame.chains
    frame["same_person_pct"] = 100 * frame.actor_matches / frame.actors
    if check_version() != version:
        raise ValueError("source changed")
    target = EVIDENCE / "freshness.csv"
    csv(target, frame)
    save(
        EVIDENCE / "freshness.json",
        dict(audit=version, source=files(("freshness",)), parents=parents, table=checksum(target)),
    )
    print(frame.to_string(index=False))


if __name__ == "__main__":
    main()
