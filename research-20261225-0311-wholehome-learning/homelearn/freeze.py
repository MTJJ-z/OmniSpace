"""Freeze the evaluation code and configurations before generating fresh households."""

from homelearn.runtime import ROOT, Cohort, digest, read, save, signature, source_signature


def fingerprint(cohort: Cohort, areas, files):
    if cohort.partition != "blind" or not areas or not files:
        raise ValueError("blind cohort, source areas and configuration files required")
    return {
        "cohort": cohort.info(),
        "areas": list(areas),
        "source": source_signature(*areas),
        "files": {name: digest(ROOT / name) for name in files},
    }


def seal(cohort: Cohort, areas, files):
    target = cohort.path / "protocol.json"
    expected = fingerprint(cohort, areas, files)
    if target.exists():
        if read(target) != expected:
            raise RuntimeError("cannot overwrite a frozen protocol")
    else:
        if (cohort.path / "generation").exists():
            raise RuntimeError("cohort already generated")
        save(target, expected)
    return signature(expected)


def check_seal(cohort: Cohort):
    target = cohort.path / "protocol.json"
    if not target.exists():
        raise RuntimeError("freeze models, thresholds, features and analysis before holdout generation")
    protocol = read(target)
    if protocol != fingerprint(cohort, protocol["areas"], protocol["files"]):
        raise RuntimeError("source or inputs changed since freeze")
    return signature(protocol)
