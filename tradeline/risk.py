"""Schedule and delivery risk: the chance each long-lead item arrives after it is needed, ranked by what waits behind it."""
import csv
import io
from datetime import timedelta

from .common import finding, parse_date, report, source, Doc
from .leadtime import MIN_VENDOR, pick_samples

PRIORITY = 0.5


def read_csv(text, need, name):
    rd = csv.DictReader(io.StringIO(text))
    if not rd.fieldnames or not need <= set(rd.fieldnames):
        raise ValueError(f"{name} needs columns {sorted(need)}")
    rows = []
    for r in rd:
        r["_line"] = rd.line_num
        rows.append(r)
    return rows


def slips(perf_text, vendor):
    out = []
    for r in read_csv(perf_text, {"vendor", "po", "promised_date", "actual_date"}, "vendor_performance"):
        if r["vendor"].strip() == vendor:
            out.append((parse_date(r["actual_date"]) - parse_date(r["promised_date"])).days)
    return out


def p_late(count, n):
    return (count + 1) / (n + 2)  # smoothed so a small sample never says 0% or 100%


def assess_risk(schedule_text, pos_text, history_rows, perf_text, as_of, awards=None, sched_name="schedule.csv"):
    """awards: item -> vendor chosen by the award memo (not yet ordered)."""
    awards = awards or {}
    sched = read_csv(schedule_text, {"item", "category", "needed_on_site", "downstream_activities"}, "schedule")
    pos = {r["item"]: r for r in read_csv(pos_text, {"po", "item", "vendor", "status", "order_date", "promised_date"}, "pos")} if pos_text else {}
    fs, rows = [], []
    for r in sched:
        item, need = r["item"], parse_date(r["needed_on_site"])
        down = int(r["downstream_activities"])
        po = pos.get(item)
        src = source(Doc(sched_name, ""), 1, r["_line"], f"{item},{r['category']},{r['needed_on_site']}")
        if po:
            vendor, promised = po["vendor"], parse_date(po["promised_date"])
            sl = slips(perf_text, vendor)
            if len(sl) < MIN_VENDOR:
                fs.append(finding(f"risk:{item}", f"{item}: too little delivery history for {vendor} to judge", "unknown", 0.0, [src],
                                  "no history: a person calls the vendor"))
                continue
            late = sum(1 for s in sl if promised + timedelta(days=s) > need)
            p, basis = p_late(late, len(sl)), f"PO {po['po']} promised {promised}; {len(sl)} past POs of {vendor} slipped {min(sl)} to {max(sl)} days"
        else:
            vendor = awards.get(item)
            samples, why = pick_samples(history_rows, r["category"], vendor)
            if samples is None:
                fs.append(finding(f"risk:{item}", f"{item}: no lead time history for {r['category']}", "unknown", 0.0, [src],
                                  "no history: a person supplies a lead time"))
                continue
            avail = (need - as_of).days / 7
            late = sum(1 for s in samples if s["weeks"] > avail)
            p, basis = p_late(late, len(samples)), f"not yet ordered; {avail:.0f} weeks left; {why}"
        score = p * down
        level = "high" if p >= 0.5 else "medium" if p >= 0.25 else "low"
        rows.append({"item": item, "vendor": vendor, "needed_on_site": str(need), "p_late": round(p, 2), "downstream_activities": down,
                     "score": round(score, 2), "level": level})
        sugg = ("expedite or split the order and check the schedule float" if level == "high"
                else "ask for a progress report and a shipping date" if level == "medium" else "keep on the normal watch list")
        fs.append(finding(f"risk:{item}", f"{item}: {p:.0%} chance of arriving after {need} ({level}); {down} activities wait on it. {basis}",
                          level, 0.6, [src], f"high risk: a person decides on {sugg}" if level == "high" else None, suggestion=sugg))
    rows.sort(key=lambda x: -x["score"])
    return report("delivery_risk", f"{sum(1 for r in rows if r['level'] == 'high')} high, {len(rows)} assessed", fs, ranking=rows)
