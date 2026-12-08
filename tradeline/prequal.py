"""Vendor pre-qualification: an evidence-backed scorecard with pass, flag or fail per criterion.
Criteria are data (a JSON file), so a team can change thresholds without touching code."""
import re
from datetime import timedelta

from .common import Doc, finding, parse_date, report, source, src_line
from .extract import lookup

KV = re.compile(r"^\s*(.+?)(?:\s+(\d{4}))?\s*:\s*(.+?)\s*$")


def read_evidence(doc):
    """key -> list of (year or None, raw value, source). Lines look like 'EMR 2025: 0.82'."""
    out = {}
    for page, n, text in doc.lines:
        m = KV.match(text)
        if m and not text.strip().lower().startswith("vendor:"):
            out.setdefault(m[1].strip().lower(), []).append((int(m[2]) if m[2] else None, m[3], source(doc, page, n, text)))
    return out


def number(raw):
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", raw)
    return float(m[0].replace(",", "")) if m else None


def judge(c, ev, as_of):
    """Returns (status, claim, source or None, confidence)."""
    rows = ev.get(c["key"].lower())
    if not rows:
        return "flag", f"{c['label']}: no evidence provided, so it cannot be verified", None, 0.5
    if c.get("pick") == "latest_year":
        rows = [max(rows, key=lambda r: r[0] or 0)]
    year, raw, src = rows[0]
    tag = f" ({year})" if year else ""
    if c["kind"] == "text_equals":
        ok = raw.strip().lower() == c["pass"].lower()
        return ("pass" if ok else "fail"), f"{c['label']}: record says '{raw}'", src, 0.95
    if c["kind"] == "date_after":
        try:
            d = parse_date(raw)
        except ValueError:
            return "flag", f"{c['label']}: could not read the date '{raw}'", src, 0.5
        if d <= as_of:
            return "fail", f"{c['label']}: expired on {d}", src, 0.95
        if d < as_of + timedelta(days=c["days"]):
            return "flag", f"{c['label']}: expires {d}, inside {c['days']} days of {as_of}", src, 0.9
        return "pass", f"{c['label']}: valid to {d}", src, 0.95
    v = number(raw)
    if v is None:
        return "flag", f"{c['label']}: value '{raw}' is not a number", src, 0.5
    if "pass_max" in c:
        st = "pass" if v <= c["pass_max"] else "fail" if v > c["fail_above"] else "flag"
        lim = f"pass up to {c['pass_max']}, fail above {c['fail_above']}"
    else:
        st = "pass" if v >= c["pass_min"] else "fail" if v < c["fail_below"] else "flag"
        lim = f"pass from {c['pass_min']}, fail below {c['fail_below']}"
    return st, f"{c['label']}{tag}: {v:g} ({lim})", src, 0.95


def evidence_via_model(doc, criteria, llm, ev):
    """Evidence lines the key: value reader could not see. The model points at where each criterion is stated;
    the value checked is that document text, so numbers and dates still come from the record itself."""
    attrs = [c["key"] for c in criteria["criteria"] if c["key"].lower() not in ev]
    if not attrs:
        return []
    try:
        found, rejected = lookup(doc, attrs, llm, "vendor evidence record")
    except ValueError:
        return []
    for attr, (lt, text) in found.items():
        y = re.search(r"\b(19|20)\d{2}\b", text)
        ev.setdefault(attr.lower(), []).append((int(y.group(0)) if y else None, text, src_line(doc, lt)))
    return rejected


def prequalify(vendor, doc, criteria, llm=None):
    if not isinstance(criteria, dict) or not isinstance(criteria.get("criteria"), list) or not criteria["criteria"]:
        raise ValueError("criteria must have a non-empty 'criteria' list")
    as_of = parse_date(criteria["as_of"])
    ev = read_evidence(doc)
    rejected = evidence_via_model(doc, criteria, llm, ev) if llm is not None else []
    fs, counts = [], {"pass": 0, "flag": 0, "fail": 0}
    for c in criteria["criteria"]:
        st, claim, src, conf = judge(c, ev, as_of)
        counts[st] += 1
        reason = None
        if st == "flag" and src is None:
            reason = "missing evidence: a person should ask the vendor or accept the gap"
        elif st == "flag":
            reason = "borderline: a person decides"
        fs.append(finding(f"prequal:{vendor}:{c['id']}", claim, st, conf, [src] if src else [], reason))
    if rejected:
        fs.append(finding(f"model:{vendor}:rejected",
                          "Dropped model output that was not in the record word for word: " + "; ".join(rejected[:10]),
                          "rejected_model_output", 0.9, [], "a person reads these items by hand"))
    verdict = "fail" if counts["fail"] else "flag" if counts["flag"] else "pass"
    return report("prequalification", f"{vendor}: {verdict} ({counts['pass']} pass, {counts['flag']} flag, {counts['fail']} fail)",
                  fs, vendor=vendor, verdict=verdict, counts=counts)
