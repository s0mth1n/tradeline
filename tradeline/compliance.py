"""Spec and submittal compliance: marks each spec requirement as complies, deviates or missing, citing both documents."""
import math
import re

from .common import finding, report, src_line, tokens
from .extract import llm_read_requirements, lookup

REQ = re.compile(r"^(\d+(?:\.\d+)+)\s+(.*?)\s+shall\s+(?:be\s+)?(.*?)\.?\s*$", re.I)
GE = re.compile(r"^(?:not\s+less\s+than|at\s+least|a\s+minimum\s+of|minimum(?:\s+of)?|no\s+less\s+than)\s+([\d.,]+)\s*(\S*)", re.I)
LE = re.compile(r"^(?:not\s+(?:exceed|more\s+than|greater\s+than)|at\s+most|no\s+more\s+than|a\s+maximum\s+of|maximum(?:\s+of)?)\s+([\d.,]+)\s*(\S*)", re.I)
EQ = re.compile(r"^(?:exactly|equal\s+to)\s+([\d.,]+)\s*(\S*)", re.I)
GE_ANY = re.compile(r"(?:not\s+less\s+than|at\s+least|a\s+minimum\s+of|minimum(?:\s+of)?|no\s+less\s+than)\s+([\d.,]+)\s*(\S*)", re.I)
LE_ANY = re.compile(r"(?:not\s+(?:exceed|more\s+than|greater\s+than)|at\s+most|no\s+more\s+than|a\s+maximum\s+of|maximum(?:\s+of)?)\s+([\d.,]+)\s*(\S*)", re.I)
EQ_ANY = re.compile(r"(?:exactly|equal\s+to)\s+([\d.,]+)\s*(\S*)", re.I)
NUM = re.compile(r"^\s*(-?[\d.,]*\d)\s*([A-Za-z%]*)")
UNITS = {"a": ("A", 1), "ka": ("A", 1000), "v": ("V", 1), "kv": ("V", 1000), "c": ("C", 1), "kg": ("kg", 1), "t": ("kg", 1000),
         "mm": ("mm", 1), "m": ("mm", 1000), "kw": ("W", 1000), "w": ("W", 1), "hz": ("Hz", 1), "kva": ("VA", 1000),
         "mva": ("VA", 1e6), "%": ("%", 1)}


def to_base(value, unit):
    u = unit.strip(".,").lower()
    if not u:
        return value, ""
    if u in UNITS:
        base, mult = UNITS[u]
        return value * mult, base
    return value, u


def _parse_pred(sec, attr, pred, lt):
    for rx, op in ((GE, ">="), (LE, "<="), (EQ, "==")):
        n = rx.match(pred)
        if n:
            return dict(section=sec, attr=attr, op=op, num=float(n[1].replace(",", "")), unit=n[2], text=pred, line=lt)
    for rx, op in ((GE_ANY, ">="), (LE_ANY, "<="), (EQ_ANY, "==")):  # model-copied phrases often keep a leading verb
        n = rx.search(pred)
        if n:
            return dict(section=sec, attr=attr, op=op, num=float(n[1].replace(",", "")), unit=n[2], text=pred, line=lt)
    return dict(section=sec, attr=attr, op="text", num=None, unit="", text=pred, line=lt)


def read_requirements(doc):
    out = []
    for lt in doc.lines:
        m = REQ.match(lt[2].strip())
        if not m:
            continue
        out.append(_parse_pred(m[1], m[2], m[3], lt))
    return out


def read_requirements_any(doc, llm=None):
    """Strict numbered 'shall' lines first. When none parse and a model is available, the model points at the
    requirement phrases and the same code parses them; anything the model returns that is not in the document is dropped."""
    reqs = read_requirements(doc)
    if reqs or llm is None:
        return reqs, []
    try:
        raw, rejected = llm_read_requirements(doc, llm)
    except ValueError:
        return [], []
    return [_parse_pred(r["section"], r["attr"], r["text"], r["line"]) for r in raw], rejected


NUM_ANY = re.compile(r"-?[\d.,]*\d")


def rows_via_model(sheet_doc, attrs, llm):
    """Datasheet values the key: value reader could not see. The model points at where each attribute is stated;
    the value handed to the checker is cut from that document text, starting at its first number."""
    try:
        found, rejected = lookup(sheet_doc, attrs, llm, "datasheet")
    except ValueError:
        return [], []
    rows = []
    for attr, (lt, text) in found.items():
        m = NUM_ANY.search(text)
        rows.append((attr, text[m.start():] if m else text, lt))
    return rows, rejected


def read_datasheet(doc):
    rows, exceptions, in_exc = [], [], False
    for lt in doc.lines:
        t = lt[2].strip()
        if re.match(r"^(exceptions|deviations)\s*:\s*$", t, re.I):
            in_exc = True
            continue
        if in_exc and t.startswith("-"):
            exceptions.append((t.lstrip("- ").strip(), lt))
            continue
        m = re.match(r"^(.+?)\s*:\s*(.+)$", t)
        if m and not t.lower().startswith("datasheet:"):
            in_exc = False
            rows.append((m[1], m[2], lt))
    return rows, exceptions


def match_key(attr, rows):
    """Best datasheet row for a requirement attribute, or (None, reason). Needs a clear single winner."""
    a = tokens(attr)
    scored = []
    for key, val, lt in rows:
        k = tokens(key)
        if not a or not k:
            continue
        inter = len(a & k)
        cover = inter / min(len(a), len(k))
        if cover >= 0.75:
            scored.append((cover, inter / len(a | k), key, val, lt))
    if not scored:
        ini = "".join(w[0] for w in re.findall(r"[A-Za-z]+", attr)).lower()
        if len(ini) >= 3:  # a datasheet that uses the initials of the spec's words, such as COP
            hit = [(0.8, 0.8, key, val, lt) for key, val, lt in rows if re.sub(r"[^A-Za-z]", "", key).lower() == ini]
            if len(hit) == 1:
                return hit[0], None
        return None, None
    scored.sort(key=lambda s: (-s[0], -s[1]))
    if len(scored) > 1 and scored[0][:2] == scored[1][:2]:
        return None, "ambiguous: several datasheet rows match this requirement equally"
    return scored[0], None


def check_compliance(spec_doc, sheet_doc, vendor=None, llm=None):
    reqs, rejected = read_requirements_any(spec_doc, llm)
    if not reqs:
        raise ValueError("no requirements found: expected numbered lines containing 'shall'")
    rows, exceptions = read_datasheet(sheet_doc)
    if not rows and llm is not None:
        mrows, mrej = rows_via_model(sheet_doc, [r["attr"] for r in reqs], llm)
        rows, rejected = rows + mrows, rejected + mrej
    fs, counts = [], {"complies": 0, "deviates": 0, "missing": 0, "uncertain": 0}
    if rejected:
        fs.append(finding(f"model:{vendor or sheet_doc.name}:rejected",
                          "Dropped model output that was not in the documents word for word: " + "; ".join(rejected[:10]),
                          "rejected_model_output", 0.9, [], "a person reads these items by hand"))
    for r in reqs:
        fid = f"req:{vendor or sheet_doc.name}:{r['section']}"
        spec_src = src_line(spec_doc, r["line"])
        best, why = match_key(r["attr"], rows)
        if best is None:
            st = "uncertain" if why else "missing"
            counts[st] += 1
            claim = f"{r['section']} {r['attr']} ({r['text']}): " + ("datasheet is ambiguous" if why else "the datasheet does not state it")
            fs.append(finding(fid, claim, st, 0.9 if st == "missing" else 0.5, [spec_src],
                              why or "missing from the submittal: a person asks the vendor or accepts the gap"))
            continue
        _, _, key, val, lt = best
        sheet_src = src_line(sheet_doc, lt)
        if r["op"] == "text":
            ok = tokens(r["text"]) <= tokens(val)
            st, conf = ("complies", 0.9) if ok else ("deviates", 0.75)
            claim = f"{r['section']} {r['attr']} shall be {r['text']}: datasheet says '{val}'"
            reason = None if ok else "text mismatch: a person confirms it is not an equivalent term"
            counts[st] += 1
            fs.append(finding(fid, claim, st, conf, [spec_src, sheet_src], reason))
            continue
        m = NUM.match(val)
        if not m:
            counts["uncertain"] += 1
            fs.append(finding(fid, f"{r['section']} {r['attr']}: datasheet value '{val}' is not a number", "uncertain", 0.4,
                              [spec_src, sheet_src], "value could not be read as a number"))
            continue
        want, wu = to_base(r["num"], r["unit"])
        got, gu = to_base(float(m[1].replace(",", "")), m[2])
        if wu != gu:
            counts["uncertain"] += 1
            fs.append(finding(fid, f"{r['section']} {r['attr']}: unit mismatch, spec in '{r['unit']}', datasheet in '{m[2]}'",
                              "uncertain", 0.4, [spec_src, sheet_src], "units differ or are unknown: a person checks"))
            continue
        same = math.isclose(got, want, rel_tol=1e-9, abs_tol=1e-9)  # 16.1 t is 16100 kg, even though 16.1 * 1000 is not exact
        ok = {">=": got >= want or same, "<=": got <= want or same, "==": same}[r["op"]]
        st = "complies" if ok else "deviates"
        counts[st] += 1
        word = {">=": "at least", "<=": "at most", "==": "exactly"}[r["op"]]
        fs.append(finding(fid, f"{r['section']} {r['attr']} shall be {word} {r['num']:g} {r['unit']}: datasheet says {val}",
                          st, 0.95, [spec_src, sheet_src], None))
    for i, (txt, lt) in enumerate(exceptions, 1):
        fs.append(finding(f"exception:{vendor or sheet_doc.name}:{i}", f"The vendor declares an exception: {txt}", "declared_exception",
                          0.95, [src_line(sheet_doc, lt)], "the vendor takes exception to the spec: a person decides"))
    verdict = "deviates" if counts["deviates"] else "incomplete" if counts["missing"] or counts["uncertain"] or exceptions else "complies"
    return report("compliance", f"{vendor or sheet_doc.name}: {verdict} ({counts['complies']} comply, {counts['deviates']} deviate, "
                  f"{counts['missing']} missing, {counts['uncertain']} uncertain)", fs, vendor=vendor, verdict=verdict, counts=counts)
