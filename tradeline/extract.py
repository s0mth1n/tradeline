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


def _match_attr(asked, got):
    """The model may rename an attribute a little. Exact (folded) match first, then token overlap."""
    a, g = asked.strip().lower(), (got or "").strip().lower()
    if a == g:
        return asked
    ta, tg = tokens(a), tokens(g)
    if ta and tg and len(ta & tg) / len(ta | tg) >= 0.6:
        return asked
    return None


LOOKUP_SCHEMA = {"type": "object", "properties": {"values": {"type": "array", "items": {"type": "object", "properties": {
    "attribute": {"type": "string"}, "phrase": {"type": "string"}}, "required": ["attribute", "phrase"]}}}, "required": ["values"]}


PHRASE_SCHEMA = {"type": "object", "properties": {"phrase": {"type": "string"}}, "required": ["phrase"]}


def lookup(doc, attrs, llm, what):
    """Ask the model where the document states each attribute, one attribute per call (small models handle a single
    question far better than a list). Returns (found, rejected): found maps the asked attribute to
    (line tuple, exact text in the document). Anything the model returns that is not in the document word for word
    lands in rejected and is never used."""
    found, rejected = {}, []
    for a in attrs:
        system = (f"This {what} is quoted below. Copy the few words that state the value of '{a}', exactly as written, "
                  "starting at the number if there is one. Example: for the attribute 'rated current' in the line 'This unit is "
                  "rated 120 A for continuous duty.', the phrase is '120 A'. If the document does not state it, leave the phrase empty. "
                  "Never guess or complete anything.")
        out = llm.json(system, doc.text[:MAX_CHARS], PHRASE_SCHEMA)
        piece = (out.get("phrase") if isinstance(out, dict) else "") or ""
        piece = piece.strip()
        if not piece:
            continue
        s = span(doc, piece)
        if s:
            found[a] = s
        else:
            rejected.append(f"{a!r}: {piece!r}")
    return found, rejected


REQ_SCHEMA = {"type": "object", "properties": {"requirements": {"type": "array", "items": {"type": "object", "properties": {
    "attribute": {"type": "string"}, "predicate": {"type": "string"}}, "required": ["attribute", "predicate"]}}}, "required": ["requirements"]}


def llm_read_requirements(doc, llm):
    """Requirements from a spec whose layout the rules do not know. The model points at text; parsing stays in code.
    Returns (raw requirements, rejected). Each raw requirement: attr, text (exact document words), line, section."""
    system = ("List every requirement in this specification. For each one give the attribute (the thing being specified, one to three "
              "words, such as 'rated current' or 'weight') and the predicate: the requirement phrase exactly as written, starting at the "
              "limiting words and including the number and unit. Example: for the sentence 'The pump shall be rated at least 15 kW.' the "
              "attribute is 'rated' or 'pump rating' and the predicate is 'at least 15 kW'. "
              "Never add, correct or guess a requirement that is not written.")
    out = llm.json(system, doc.text[:MAX_CHARS], REQ_SCHEMA)
    reqs, rejected = [], []
    items = out.get("requirements") if isinstance(out, dict) else []
    for i, r in enumerate(items if isinstance(items, list) else [], 1):
        if not isinstance(r, dict):
            continue
        a, p = (r.get("attribute") or "").strip(), (r.get("predicate") or "").strip()
        s = span(doc, p) if p else None
        if not a or not s:
            rejected.append(f"{a!r} / {p!r}")
            continue
        reqs.append({"attr": a, "text": s[1], "line": s[0], "section": f"M{i}"})
    return reqs, rejected


SUPPLIERS_SCHEMA = {"type": "object", "properties": {"rows": {"type": "array", "items": {"type": "object", "properties": {
    "vendor": {"type": "string"}, "category": {"type": "string"}, "region": {"type": "string"}, "certifications": {"type": "string"},
    "source": {"type": "string"}}, "required": ["vendor", "category", "source"]}}}, "required": ["rows"]}


def llm_read_suppliers(doc, llm):
    """Supplier rows from a list that is not the expected CSV. Every field must appear in the text word for word.
    Returns (rows, rejected); rows carry _line for sourcing, like read_suppliers."""
    system = ("List the suppliers named in this document. For each, copy the vendor name, the category it supplies, the regions and "
              "certifications if stated, and where the record came from (the source), exactly as written. Never invent a supplier or a source.")
    out = llm.json(system, doc.text[:MAX_CHARS], SUPPLIERS_SCHEMA)
    rows, rejected = [], []
    items = out.get("rows") if isinstance(out, dict) else []
    for r in items if isinstance(items, list) else []:
        if not isinstance(r, dict):
            continue
        v = span(doc, r.get("vendor"))
        src = span(doc, r.get("source"))
        if not v or not src:
            rejected.append(f"{r.get('vendor')!r}")
            continue
        row = {"vendor": v[1], "source": src[1], "_line": v[0], "category": "", "region": "", "certifications": ""}
        ok = True
        for k in ("category", "region", "certifications"):
            piece = (r.get(k) or "").strip()
            if piece:
                s = span(doc, piece)
                if s:
                    row[k] = s[1]
                elif k == "category":
                    ok = False
        if ok:
            rows.append(row)
        else:
            rejected.append(f"{r.get('vendor')!r}")
    return rows, rejected


HISTORY_SCHEMA = {"type": "object", "properties": {"orders": {"type": "array", "items": {"type": "object", "properties": {
    "category": {"type": "string"}, "vendor": {"type": "string"}, "phrase": {"type": "string"}}, "required": ["category", "vendor", "phrase"]}}},
    "required": ["orders"]}

DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4}")


def llm_read_history(doc, llm):
    """Past order records from prose history. The model points at text; weeks are computed from the document's own
    dates or durations, never from the model. Returns rows shaped like read_history (category, vendor, weeks, row)."""
    from .common import parse_date
    system = ("List the past orders in this document. For each, copy the category, the vendor, and the phrase that says when it was "
              "ordered and received. The phrase must be one continuous span of the document that contains both the ordered date and the "
              "received date, copied exactly as written. Example: for the line 'Ordered a widget from Apex on 2025-01-05, received "
              "2025-03-02.' the phrase is '2025-01-05, received 2025-03-02'. If the document gives a duration instead (for example "
              "'took 8 weeks'), copy that. Never guess a date or a duration.")
    out = llm.json(system, doc.text[:MAX_CHARS], HISTORY_SCHEMA)
    rows, rejected = [], []
    items = out.get("orders") if isinstance(out, dict) else []
    for r in items if isinstance(items, list) else []:
        if not isinstance(r, dict):
            continue
        cat, ven, ph = span(doc, r.get("category")), span(doc, r.get("vendor")), span(doc, r.get("phrase"))
        if not cat or not ven or not ph:
            rejected.append(f"{r.get('vendor')!r}")
            continue
        w = None
        dates = DATE.findall(ph[1])
        if len(dates) >= 2:
            try:
                a, b = parse_date(dates[0]), parse_date(dates[1])
                w = abs((b - a).days) / 7
            except ValueError:
                w = None
        if w is None:
            w = weeks(ph[1])
        if not w or w <= 0:
            rejected.append(f"{r.get('vendor')!r}: {ph[1]!r}")
            continue
        rows.append({"category": cat[1].strip().lower(), "vendor": ven[1].strip(), "weeks": w, "row": ph[0][1]})
    if not rows and not rejected:
        rejected.append("no orders read")
    return rows, rejected
