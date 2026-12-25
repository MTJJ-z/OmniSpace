import pytest

from homelearn.reports.shift import old_rule


def test_first_exit_counts_actions_on_the_review_day_only_and_keeps_rejections():
    days = [
        {
            "day": 0,
            "version": 1,
            "next_version": 1,
            "reply": "reject_update",
            "action": "cool",
            "target": 25,
            "origin": "policy_only",
        },
        {
            "day": 1,
            "version": 1,
            "next_version": None,
            "reply": "disable",
            "action": "cool",
            "target": 25,
            "origin": "adjust",
        },
        {"day": 2, "version": None, "next_version": 2, "reply": "accept", "action": "off"},
    ]
    truth = [{"day": t, "mode": "cool", "target": 22} for t in range(3)]
    single = old_rule({"days": days}, truth, 0, 1)
    assert single["retained"] == single["declined_update"] == single["retained_despite_miss"] == 1
    stopped = old_rule({"days": days}, truth, 0, 3)
    assert stopped["stopped"] == 1 and stopped["updated"] == 0
    assert stopped["misses"] == 2 and stopped["silent_misses"] == stopped["visible_misses"] == 1
    assert stopped["any_miss"] == 1 and stopped["retained_despite_miss"] == 0
    days[1]["next_version"] = 2
    days[1]["reply"] = "accept_update"
    assert old_rule({"days": days}, truth, 0, 3)["updated"] == 1
    days[1]["reply"] = "reject_update"
    with pytest.raises(ValueError, match="compatible"):
        old_rule({"days": days}, truth, 0, 3)
    with pytest.raises(ValueError, match="incomplete"):
        old_rule({"days": days}, truth, 0, 4)
