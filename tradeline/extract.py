"""Reading messy bids with a model, without letting it invent anything.
The model may only point at text. Every description, price, exclusion and lead time it returns must appear in the
document (ignoring case); anything that does not is dropped and listed. Numbers are parsed from the document's own words."""
import re

from .common import money, tokens

SCHEMA = {"type": "object", "properties": {
    "line_items": {"type": "array", "items": {"type": "object", "properties": {
        "description": {"type": "string"}, "price": {"type": "string"}}, "required": ["description", "price"]}},
    "exclusions": {"type": "array", "items": {"type": "string"}},
    "conditions": {"type": "array", "items": {"type": "string"}},
    "lead_time": {"type": "string"}}, "required": ["line_items", "exclusions", "conditions", "lead_time"]}
SYSTEM = ("Extract the priced line items, the exclusions, the conditions (for example price validity or escalation) and the lead time from this vendor quotation. "
          "Copy every description, price and phrase exactly as written in the document. "
          "Never add, correct or guess anything that is not written in the document.")
MAX_CHARS = 5000


def span(doc, piece):
    """(line tuple, exact text in the document) for the first line holding piece, ignoring case, else None."""
    p = (piece or "").strip().rstrip(".,;:")
    if not p:
        return None
    for lt in doc.lines:
        i = lt[2].lower().find(p.lower())
        if i >= 0:
            return lt, lt[2][i:i + len(p)]
    return None


def weeks(text):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(weeks?|wks?|months?|mos?)\b", text or "", re.I)
    if not m:
        return None
    v = float(m[1])
    return v * 4.345 if m[2].lower().startswith("m") else v


def llm_extract_bid(doc, llm):
    out = llm.json(SYSTEM, doc.text[:MAX_CHARS], SCHEMA)
    bid = {"items": [], "exclusions": [], "conditions": [], "lead_weeks": None, "validity_days": None, "lead_line": None,
           "via": "model:" + getattr(llm, "name", "local"), "rejected": []}
    seen = set()
    for it in out.get("line_items", []) if isinstance(out, dict) else []:
        d, p = span(doc, it.get("description")), span(doc, it.get("price"))
        m = money(p[1]) if p else None
        if not d or not p or not m or d[0][1] != p[0][1] and abs(d[0][1] - p[0][1]) > 1:
            bid["rejected"].append(f"{it.get('description')!r} / {it.get('price')!r}")
            continue
        key = (d[1].lower(), m[1])
        if key in seen:
            continue
        seen.add(key)
        bid["items"].append({"no": str(len(bid["items"]) + 1), "text": d[1], "tok": tokens(d[1]), "cur": m[0], "price": m[1], "line": p[0]})
    for e in out.get("exclusions", []) if isinstance(out, dict) else []:
        s = span(doc, e)
        if s:
            bid["exclusions"].append({"text": s[1], "tok": tokens(s[1]), "line": s[0]})
        else:
            bid["rejected"].append(f"exclusion {e!r}")
    for c in out.get("conditions", []) if isinstance(out, dict) else []:
        s = span(doc, c)
        if s:
            bid["conditions"].append({"text": s[1], "tok": tokens(s[1]), "line": s[0]})
            v = re.search(r"valid\s+(?:for\s+)?(\d+)\s+days", s[1].lower())
            if v:
                bid["validity_days"] = int(v[1])
        else:
            bid["rejected"].append(f"condition {c!r}")
    s = span(doc, out.get("lead_time")) if isinstance(out, dict) else None
    if s and weeks(s[1]) is not None:
        bid["lead_weeks"], bid["lead_line"] = weeks(s[1]), s[0]
    elif isinstance(out, dict) and out.get("lead_time"):
        bid["rejected"].append(f"lead time {out.get('lead_time')!r}")
    return bid
