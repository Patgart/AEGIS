import re

from aegis import mailmap


def group(sender, mails, passed=0, spf=0, dkim=0, ask=False, decision="", gateway=False):
    return {"sender": sender, "mails": mails, "passed": passed, "spf": spf, "dkim": dkim, "ask": ask, "decision": decision, "gateway": gateway}


def policy(value, more=""):
    return {"policy": value, "record": f"v=DMARC1; p={value}{more}"}


def height(band):
    points = [float(y) for y in re.findall(r"[ML]\S+ ([\d.]+)", band["path"])]
    return abs(points[-1] - points[0])


OWN, STRANGER = group("own.net", 900, 900, 900, 900), group("other.net", 100, ask=True)


def test_failing_mail_ends_where_the_policy_sends_it():
    for value, end in ("none", "delivered"), ("quarantine", "spam"), ("reject", "refused"):
        m = mailmap.picture([OWN, STRANGER], policy(value))
        assert (m["end"], m["passed"], m["failed"], m["applied"]) == (end, 900, 100, value)
    assert mailmap.picture([OWN], None)["end"] == "delivered" and "no valid policy" in mailmap.picture([OWN], None)["remark"]


def test_a_tried_policy_changes_only_the_picture():
    m = mailmap.picture([OWN, STRANGER], policy("none"), "reject")
    assert (m["policy"], m["applied"], m["end"]) == ("none", "reject", "refused") and m["bands"][-1]["kind"] == "tried"
    assert mailmap.picture([OWN, STRANGER], policy("none"), "nonsense")["applied"] == "none"


def test_test_mode_is_one_step_milder():
    assert mailmap.in_force(policy("reject", "; t=y"))[0] == "quarantine" and mailmap.in_force(policy("quarantine", "; t=y"))[0] == "none"
    assert mailmap.in_force(policy("reject", "; pct=20"))[0] == "reject" and "part" in mailmap.in_force(policy("reject", "; pct=20"))[1]


def test_heights_are_to_scale_and_small_senders_stay_visible():
    m = mailmap.picture([OWN, STRANGER, group("tiny.net", 1)], policy("none"))
    raw = [height(b) for b in m["bands"] if b["kind"] == "raw"]
    assert abs(raw[0] - mailmap.ALL * 900 / 1001) < 0.2 and min(raw) >= mailmap.THIN - 0.11


def test_undecided_senders_are_never_hidden_among_the_small_ones():
    many = [group(f"s{i}.net", 1000 - i, 1000 - i, 1000 - i) for i in range(20)] + [group("ask.net", 2, ask=True)]
    rows = mailmap.picture(many, policy("none"))["rows"]
    assert len(rows) == mailmap.ROWS and "ask.net" in [r["name"] for r in rows]
    assert rows[-1]["name"] == "14 smaller senders" and not rows[-1]["sender"] and sum(r["mails"] for r in rows) == sum(g["mails"] for g in many)


def test_no_mail_gives_no_map():
    assert mailmap.picture([], policy("none")) is None and mailmap.picture([group("a", 0)], policy("none")) is None
    only = mailmap.picture([STRANGER], policy("none"))
    assert only["passed"] == 0 and only["gate"]["high"] > 0
