"""Post-materialization audit. This is the only bridge for checking labels against sealed answers."""

import argparse

import duckdb

from homelearn.runtime import read, save
from homelearn.storage import settings


def audit(cohort):
    base = cohort.path
    counts = read(base / "examples.json")["counts"]
    with duckdb.connect(config={"threads": "2", "memory_limit": "512MB"}) as db:
        examples = db.read_parquet((base / "examples" / "*.parquet").as_posix(), filename=True)
        truth = db.read_parquet(
            (base / "sealed" / "*" / "outcomes.parquet").as_posix(), filename=True, union_by_name=True
        )
        examples.create_view("examples")
        truth.create_view("truth")
        check = db.sql("""
            with samples as (select *,regexp_extract(filename,'H[0-9]+') as household from examples),
                 latent as (select *,regexp_extract(filename,'H[0-9]+') as household from truth)
            select count(*) as joined, count(distinct (s.household,s.day)) as unique_days,
                count(*) filter (l.present) as present_days,
                count(*) filter (l.mode<>'off') as natural_starts,
                count(s.start) as start_examples,count(s.setpoint) as targets,
                count(*) filter (s.start is not null and
                  (not l.present or s.tick<>l.tick or s.start<>cast(l.mode<>'off' as int))) as wrong_start,
                count(*) filter (s.mode is not null and
                  (s.start is distinct from 1 or s.mode<>cast(l.mode='heat' as int))) as wrong_mode,
                count(*) filter (s.setpoint is not null and
                  (s.start is distinct from 1 or l.target is distinct from s.setpoint)) as wrong_target,
                count(*) filter (s.duration is not null and s.duration<>l.duration*10) as wrong_duration,
                count(*) filter (s.reach is not null and (s.reach>=s.duration or s.duration is null)) as bad_reach,
                count(*) filter (s.start is not null and (s.start_ready<=s.tick or s.eligibility<>'eligible'))
                    as bad_clock
            from samples s join latent l using(household,day)
        """)
        results = dict(zip(check.columns, check.fetchall()[0], strict=True))
        days = cohort.days * cohort.homes
        if (
            days != results["unique_days"]
            or days != results["joined"]
            or counts["tasks"]["start"] != results["start_examples"]
            or any(results[k] for k in results if k.startswith(("wrong", "bad")))
        ):
            raise RuntimeError(results)
        timing = db.sql("""
            with ranked as (select filename,day,start,setpoint,
               count(start) over w as n, count(setpoint) over w as m from examples
               window w as (partition by filename order by day))
            select count(*) filter (n=15 and start is not null) as enough_start,
                   count(*) filter (m=15 and setpoint is not null) as enough_target,
                   median(day+1) filter (n=15 and start is not null) as start_day,
                   median(day+1) filter (m=15 and setpoint is not null) as target_day,
                   quantile_cont(day+1,.9) filter (m=15 and setpoint is not null) as target_day_p90,
                   median(m) filter (n=15 and start is not null) as targets_by_15th,
                   count(*) filter (day=14 and m=15) as already_15
            from ranked
        """)
        results["timing"] = dict(zip(timing.columns, timing.fetchall()[0], strict=True))
    save(base / "audit.json", results)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cohort", nargs="+")
    for name in parser.parse_args().cohort:
        print(name, audit(settings(name)))
