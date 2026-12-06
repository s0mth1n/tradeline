"""Bid leveling: put every bid on the same scope, price what a bid leaves out, and rank on the leveled total."""
import re

from .extract import llm_extract_bid
from .common import finding, median, money, parse_date, report, src_line, tokens

SCOPE = re.compile(r"^\s*(S\d+)[.)]\s+(.+?)\s*$")
ITEM = re.compile(r"^\s*(\d+)[.)]\s+(.*?)[\s.]*\s((?:Rs\.?|INR|USD|\$|EUR)\s?[\d,]+(?:\.\d+)?)\s*$")
QTY_PRICE = re.compile(r"(\d[\d,]*)\s*[x\u00d7]\s*((?:Rs\.?|INR|USD|\$|EUR)\s?[\d,]+(?:\.\d+)?)", re.I)
COVER, AMBIG, EXCL = 0.6, 0.1, 0.5
CONDITION_WORDS = ("subject to", "escalation", "adjust", "unless", "provided that", "excluding")


def parse_rfq(doc):
    items = []
    for lt in doc.lines:
        m = SCOPE.match(lt[2])
        if m:
            items.append({"id": m[1], "text": m[2], "tok": tokens(m[2]), "line": lt})
    if not items:
        raise ValueError("no scope items found: expected lines like 'S1. Main switchboard'")
    return items


def parse_bid(doc):
    bid = {"items": [], "exclusions": [], "conditions": [], "lead_weeks": None, "validity_days": None, "lead_line": None,
           "stated_total": None}
    section = None
    for lt in doc.lines:
        t = lt[2].strip()
        if not t:
            continue
        low = t.lower()
        if low.endswith(":") and low[:-1] in ("line items", "exclusions", "conditions", "notes"):
            section = low[:-1]
            continue
        m = re.match(r"^lead time\s*:\s*(\d+(?:\.\d+)?)\s*weeks?", low)
        if m:
            bid["lead_weeks"], bid["lead_line"] = float(m[1]), lt
            continue
        if section == "line items":
            m = ITEM.match(t)
            if m:
                cur, val = money(m[3])
                it = {"no": m[1], "text": m[2], "tok": tokens(m[2]), "cur": cur, "price": val, "line": lt}
                q = QTY_PRICE.search(m[2])
                if q:
                    it["qty_x_unit"] = (float(q[1].replace(",", "")), money(q[2])[1])
                bid["items"].append(it)
            elif low.startswith("total") and money(t):
                bid["stated_total"] = (money(t)[1], lt)
        elif section in ("exclusions", "conditions") and t.startswith("-"):
            body = t.lstrip("- ").strip()
            bid[section].append({"text": body, "tok": tokens(body), "line": lt})
            v = re.search(r"valid\s+(?:for\s+)?(\d+)\s+days", body.lower())
            if v:
                bid["validity_days"] = int(v[1])
    return bid


def parse_any(doc, scope, llm=None):
    """Rules first. If the rules find too little (a bid in a layout they do not know) and a local model is given,
    the model reads it, and its output is checked against the text."""
    bid = parse_bid(doc)
    bid.setdefault("via", "rules")
    bid.setdefault("rejected", [])
    if llm is not None and (len(bid["items"]) < max(2, len(scope) // 2) or bid["lead_weeks"] is None):
        try:
            mb = llm_extract_bid(doc, llm)
        except ValueError as e:
            bid["rejected"].append(f"model failed: {e}")
            return bid
        if len(mb["items"]) > len(bid["items"]):
            return mb
        bid["rejected"] += mb["rejected"]
        if bid["lead_weeks"] is None and mb["lead_weeks"] is not None:
            bid["lead_weeks"], bid["lead_line"] = mb["lead_weeks"], mb["lead_line"]
    return bid


def match_scope(scope, bid):
    """scope id -> (item or None, ambiguous flag). One bid line may serve only one scope item."""
    result, used = {}, set()
    scored = []
    for s in scope:
        c = []
        for it in bid["items"]:
            if s["tok"]:
                c.append((len(s["tok"] & it["tok"]) / len(s["tok"]), it))
        c.sort(key=lambda x: -x[0])
        scored.append((s, c))
    for s, c in scored:
        good = [x for x in c if x[0] >= COVER]
        if not good:
            result[s["id"]] = (None, False)
            continue
        amb = len(good) > 1 and good[0][0] - good[1][0] < AMBIG
        result[s["id"]] = (good[0][1], amb)
    return result


def excluded(s, bid):
    for e in bid["exclusions"]:
        if len(s["tok"] & e["tok"]) / len(s["tok"]) >= EXCL:
            return e
    return None


def level_bids(rfq_doc, bid_docs, eligibility=None, as_of=None, llm=None):
    """bid_docs: vendor -> Doc. eligibility: vendor -> (bool, reason) from earlier specialists."""
    if not bid_docs:
        raise ValueError("at least one bid is required")
    eligibility = eligibility or {}
    scope = parse_rfq(rfq_doc)
    parsed = {v: parse_any(d, scope, llm) for v, d in bid_docs.items()}
    matches = {v: match_scope(scope, b) for v, b in parsed.items()}
    refs = {}
    for s in scope:
        prices = [m[s["id"]][0]["price"] for m in matches.values()
                  if m[s["id"]][0] is not None and m[s["id"]][0]["price"] > 0 and not excluded(s, parsed[next(k for k in matches if matches[k] is m)])]
        refs[s["id"]] = median(prices) if prices else None
    findings, rows = [], []
    for v, b in parsed.items():
        doc = bid_docs[v]
        quoted = sum(i["price"] for i in b["items"])
        imputed, notes, ambiguous, blind = 0.0, [], 0, False
        cur = {i["cur"] for i in b["items"]}
        if len(cur) > 1:
            raise ValueError(f"{v}: mixed currencies {sorted(cur)} in one bid")
        for s in scope:
            item, amb = matches[v][s["id"]]
            ex = excluded(s, b)
            if amb:
                ambiguous += 1
                findings.append(finding(f"level:{v}:{s['id']}:ambiguous", f"{v}: scope {s['id']} matches more than one bid line",
                                        "ambiguous", 0.4, [src_line(rfq_doc, s["line"]), src_line(doc, item["line"])],
                                        "two bid lines fit this scope item: a person picks the right one"))
            if ex is not None or item is None:
                ref = refs[s["id"]]
                why = "excluded by the bidder" if ex is not None else "not priced in the bid"
                srcs = [src_line(rfq_doc, s["line"])] + ([src_line(doc, ex["line"])] if ex is not None else [])
                if ref is None:
                    blind = True
                    findings.append(finding(f"level:{v}:{s['id']}:gap", f"{v}: {s['id']} {s['text']} is {why} and no other bid prices it",
                                            "gap", 0.3, srcs, "no reference price exists: a person must price this scope item"))
                else:
                    imputed += ref
                    notes.append(s["id"])
                    findings.append(finding(f"level:{v}:{s['id']}:imputed", f"{v}: {s['id']} {s['text']} is {why}; added {ref:,.0f} (median of other bids)",
                                            "imputed", 0.7, srcs, None, amount=ref))
            elif item["price"] == 0:
                findings.append(finding(f"level:{v}:{s['id']}:included", f"{v}: {s['id']} is stated as included at zero price",
                                        "included", 0.8, [src_line(doc, item["line"])],
                                        "a zero price needs a person to confirm the scope really is included"))
        for it in b["items"]:
            if "qty_x_unit" in it and abs(it["qty_x_unit"][0] * it["qty_x_unit"][1] - it["price"]) > 0.5:
                findings.append(finding(f"level:{v}:arithmetic:{it['no']}",
                                        f"{v}: line {it['no']} says {it['qty_x_unit'][0]:g} x {it['qty_x_unit'][1]:,.0f} = {it['qty_x_unit'][0] * it['qty_x_unit'][1]:,.0f}, "
                                        f"but the line price is {it['price']:,.0f}", "arithmetic", 0.95, [src_line(doc, it["line"])],
                                        "the line does not add up: a person asks the vendor which number is right"))
        st = b.get("stated_total")
        if st and abs(st[0] - quoted) > 0.5:
            findings.append(finding(f"level:{v}:total_mismatch", f"{v}: the bid states a total of {st[0]:,.0f}, but its priced lines add up to {quoted:,.0f}",
                                    "arithmetic", 0.95, [src_line(doc, st[1])],
                                    "the stated total does not match the lines: a person asks the vendor which is right"))
        if b["via"] != "rules":
            findings.append(finding(f"level:{v}:model_read", f"{v}: the bid layout was not recognized by the rules; read by {b['via']}. "
                                    f"{len(b['items'])} priced lines found, each checked against the text", "model_read", 0.75,
                                    [src_line(doc, i["line"]) for i in b["items"][:3]], None))
        if b["rejected"]:
            findings.append(finding(f"level:{v}:model_rejected", f"{v}: {len(b['rejected'])} model outputs were not in the document and were dropped",
                                    "rejected_model_output", 0.9, [], "something may have been missed: a person skims the bid"))
        unresolved = [c for c in b["conditions"] if any(w in c["text"].lower() for w in CONDITION_WORDS)]
        for i, c in enumerate(unresolved, 1):
            findings.append(finding(f"level:{v}:condition:{i}", f"{v}: open condition: {c['text']}", "condition", 0.6,
                                    [src_line(doc, c["line"])], "the condition can change the price: a person decides how to treat it"))
        expired = None
        if as_of and b["validity_days"] is not None:
            try:
                bd = parse_date(next(l[2].split(":", 1)[1] for l in doc.lines if l[2].lower().startswith("date:")))
                if (as_of - bd).days > b["validity_days"]:
                    expired = f"prices valid {b['validity_days']} days from {bd}, which is before {as_of}"
                    findings.append(finding(f"level:{v}:validity", f"{v}: {expired}", "expired", 0.9,
                                            [src_line(doc, next(c["line"] for c in b["conditions"] if "valid" in c["text"].lower()))],
                                            "bid price validity has run out: a person asks for a refresh"))
            except (StopIteration, ValueError, IndexError):
                pass
        ok, reason = eligibility.get(v, (True, None))
        rows.append({"vendor": v, "quoted_total": quoted, "imputed_total": round(imputed, 2), "leveled_total": round(quoted + imputed, 2),
                     "imputed_scope": notes, "lead_weeks": b["lead_weeks"], "currency": next(iter(cur)) if cur else None,
                     "eligible": ok, "ineligible_reason": None if ok else reason, "ambiguous": ambiguous,
                     "open_conditions": len(unresolved), "read_by": b["via"], "unpriceable_gap": blind, "validity_expired": expired})
    ranked = sorted((r for r in rows if r["eligible"] and not r["unpriceable_gap"]), key=lambda r: r["leveled_total"])
    for i, r in enumerate(ranked, 1):
        r["rank"] = i
    rec = ranked[0] if ranked else None
    conf, why = None, []
    if rec is None:
        findings.append(finding("level:recommendation", "No eligible bid can be ranked", "no_recommendation", 0.0, [],
                                "every bid is ineligible or has an unpriceable gap: a person decides"))
    else:
        conf = 0.9
        total = rec["leveled_total"]
        share = rec["imputed_total"] / total if total else 0
        conf -= 0.25 * share
        if share:
            why.append(f"{share:.0%} of the total is imputed")
        if len(ranked) > 1 and (ranked[1]["leveled_total"] - total) / total < 0.03:
            conf -= 0.2
            why.append("margin to the runner-up is under 3%")
        if rec["read_by"] != "rules":
            conf -= 0.1
            why.append("the bid was read by a model")
        conf -= 0.1 * rec["ambiguous"] + 0.15 * (rec["open_conditions"] > 0)
        if rec["ambiguous"]:
            why.append("ambiguous scope matches")
        if rec["open_conditions"]:
            why.append("an open condition")
        if len(ranked) < 3:
            conf = min(conf, 0.6)
            why.append("fewer than three eligible bids")
        conf = max(conf, 0.0)
        low = conf < 0.5
        findings.append(finding("level:recommendation",
                                f"Lowest leveled eligible bid: {rec['vendor']} at {rec['currency']} {total:,.0f}" + (f" ({'; '.join(why)})" if why else ""),
                                "recommended", conf, [], "confidence is below 0.5: a person decides" if low else None))
    return report("bid_leveling", f"{len(rows)} bids leveled on {len(scope)} scope items" + (f"; best: {rec['vendor']}" if rec else "; no recommendation"),
                  findings, bids=sorted(rows, key=lambda r: r["leveled_total"]), recommended=rec["vendor"] if rec else None,
                  recommendation_confidence=None if conf is None else round(conf, 2))
