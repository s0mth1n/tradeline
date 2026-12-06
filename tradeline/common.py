"""Shared formats. Every specialist returns a Report made of Findings; every Finding carries sources and a confidence."""
import re
from datetime import date, datetime

PAGE = re.compile(r"^-{2,}\s*page\s+(\d+)(?:\s*[:\-]\s*(.*?))?\s*-{2,}\s*$", re.I)


class Doc:
    """A text document with page and line addressing. Pages start at 1; lines are numbered within the document."""

    def __init__(self, name, text):
        self.name, self.text = name, text
        self.lines = []  # (page, line_no, text)
        page = 1
        for n, raw in enumerate(text.splitlines(), 1):
            m = PAGE.match(raw.strip())
            if m:
                page = int(m[1])
                continue
            self.lines.append((page, n, raw.rstrip()))

    def find(self, excerpt):
        for page, n, t in self.lines:
            if excerpt.strip() and excerpt.strip() in t:
                return page, n
        return None


def docs_from(mapping):
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("documents must be an object of name -> text")
    out = {}
    for k, v in mapping.items():
        if not isinstance(k, str) or not isinstance(v, str):
            raise ValueError("document names and texts must be strings")
        out[k] = Doc(k, v)
    return out


def source(doc, page, line, excerpt):
    return {"doc": doc.name, "page": page, "line": line, "excerpt": excerpt.strip()[:200]}


def src_line(doc, line_tuple):
    page, n, t = line_tuple
    return source(doc, page, n, t)


def finding(fid, claim, status, confidence, sources, handoff=None, **extra):
    """status is a short machine word. handoff is None or a reason string: a person decides."""
    f = {"id": fid, "claim": claim, "status": status, "confidence": round(confidence, 2),
         "sources": sources, "handoff": {"needed": bool(handoff), "reason": handoff}}
    f.update(extra)
    return f


def report(specialist, summary, findings, **extra):
    needs = [f["id"] for f in findings if f["handoff"]["needed"]]
    confs = [f["confidence"] for f in findings]
    r = {"specialist": specialist, "summary": summary, "findings": findings,
         "confidence": round(min(confs), 2) if confs else None,
         "handoff": {"needed": bool(needs), "finding_ids": needs}, "synthetic_data": True}
    r.update(extra)
    return r


STOP = {"the", "a", "an", "of", "and", "or", "to", "for", "with", "in", "on", "by", "at", "is", "be", "shall", "per", "as"}


def stem(w):
    for suf in ("ing", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def tokens(text):
    words = re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", text.lower())
    return {stem(w) for w in words if w not in STOP}


CUR = {"rs": "INR", "rs.": "INR", "inr": "INR", "\u20b9": "INR", "$": "USD", "usd": "USD", "eur": "EUR"}
MULT = {"k": 1e3, "m": 1e6, "mn": 1e6, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "cr": 1e7, "crore": 1e7, "crores": 1e7}
AMOUNT = re.compile(r"(Rs\.?|INR|\u20b9|USD|\$|EUR)\s?([\d,]+(?:\.\d+)?)(?:\s?(k|mn|m|lakhs?|lac|crores?|cr)\b)?", re.I)
AMOUNT_AFTER = re.compile(r"([\d,]+(?:\.\d+)?)\s?(k|mn|m|lakhs?|lac|crores?|cr)?\s?(INR|USD|EUR)\b", re.I)


def money(s):
    """First amount in a string like 'Rs 1,234,567.50', 'Rs. 1.3M', 'INR 2 lakh', '$1,200' or '450,000 INR'.
    Returns (currency, value) or None."""
    m = AMOUNT.search(s)
    if m:
        cur, num, mult = CUR[m[1].lower()], m[2], m[3]
    else:
        m = AMOUNT_AFTER.search(s)
        if not m:
            return None
        cur, num, mult = CUR[m[3].lower()], m[1], m[2]
    try:
        v = float(num.replace(",", ""))
    except ValueError:
        return None
    return cur, v * (MULT[mult.lower()] if mult else 1)


def parse_date(s):
    s = s.strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"not a date: {s!r}")


def quantile(sorted_vals, q):
    if not sorted_vals:
        raise ValueError("no values")
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = q * (len(sorted_vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def median(vals):
    return quantile(sorted(vals), 0.5)


def check_finite(**kw):
    for k, v in kw.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
            raise ValueError(f"{k} must be a finite number")
