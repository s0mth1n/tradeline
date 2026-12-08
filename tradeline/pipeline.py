"""The suite end to end: each specialist feeds the next, and the output is an award memo that a person signs off."""
import json
import os
from datetime import date

from .common import Doc, finding, parse_date, report
from .compliance import check_compliance
from .leadtime import predict_lead_time, read_history_any
from .discovery import discover_vendors, find_equivalents
from .leveling import level_bids
from .prequal import prequalify
from .questions import vendor_questions
from .risk import assess_risk, read_csv


def verify_grounding(result, docs):
    """Every source in every finding must point to a real line, and its excerpt must appear there word for word.
    docs: name -> Doc. Returns counts and a list of failures."""
    checked, bad = 0, []

    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("sources"), list):
                for s in o["sources"]:
                    yield o.get("id"), s
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)

    for fid, s in walk(result):
        checked += 1
        d = docs.get(s.get("doc"))
        ok = False
        if d is not None:
            for page, n, text in d.lines:
                if n == s.get("line") and page == s.get("page") and s.get("excerpt") and s["excerpt"].strip() in text:
                    ok = True
                    break
        if not ok:
            bad.append({"finding": fid, "source": s})
    return {"sources_checked": checked, "failures": bad, "grounded": not bad}


def load_package(path):
    mp = os.path.join(path, "package.json")
    if not os.path.isfile(mp):
        raise ValueError(f"no package.json in {path}")
    m = json.load(open(mp))
    docs = {}

    def get(rel):
        full = os.path.realpath(os.path.join(path, rel))
        if not full.startswith(os.path.realpath(path) + os.sep):
            raise ValueError(f"{rel} is outside the package folder")
        if rel not in docs:
            with open(full, encoding="utf-8") as f:
                docs[rel] = Doc(rel, f.read())
        return docs[rel]

    return m, get, docs


def run_package(path, llm=None):
    m, get, docs = load_package(path)
    as_of = parse_date(m["as_of"])
    criteria = json.loads(get(m["criteria"]).text)
    if parse_date(criteria["as_of"]) != as_of:
        raise ValueError("criteria as_of and package as_of differ")
    steps, eligibility, notes = {}, {}, []
    spec = get(m["spec"])
    for v, f in m["bidders"].items():
        pq = prequalify(v, get(f["prequal"]), criteria)
        steps.setdefault("prequalification", {})[v] = pq
        ok, why = pq["verdict"] != "fail", None
        if not ok:
            why = "failed pre-qualification: " + "; ".join(x["claim"] for x in pq["findings"] if x["status"] == "fail")[:300]
        if f.get("submittal"):
            cr = check_compliance(spec, get(f["submittal"]), v, llm)
            steps.setdefault("compliance", {})[v] = cr
            if cr["verdict"] == "deviates" and ok:
                ok, why = False, "deviates from the spec: " + "; ".join(x["claim"] for x in cr["findings"] if x["status"] == "deviates")[:300]
        else:
            notes.append(finding(f"memo:{v}:no_submittal", f"{v}: no submittal on file, so spec compliance is unchecked", "unchecked", 0.9, [],
                                 "ask the vendor for a datasheet"))
        eligibility[v] = (ok, why)
    lv = level_bids(get(m["rfq"]), {v: get(f["bid"]) for v, f in m["bidders"].items()}, eligibility, as_of, llm)
    steps["bid_leveling"] = lv
    hist = read_history_any(get(m["history"]).text, llm)
    leads = {}
    for b in lv["bids"]:
        leads[b["vendor"]] = predict_lead_time(hist, m["category"], b["vendor"], m["history"], b["lead_weeks"])
    steps["lead_time"] = leads
    rec = lv["recommended"]
    sched = get(m["schedule"])
    risk = assess_risk(sched.text, get(m["pos"]).text if m.get("pos") else None, hist, get(m["performance"]).text, as_of,
                       {m["item"]: rec} if rec else {}, m["schedule"])
    steps["delivery_risk"] = risk
    if m.get("catalog"):
        steps["product_discovery"] = find_equivalents(spec, {rel: get(rel) for rel in m["catalog"]}, set(m.get("considered_products", [])), llm)
    if m.get("suppliers"):
        perf = [{"vendor": r["vendor"].strip(), "slip_days": (parse_date(r["actual_date"]) - parse_date(r["promised_date"])).days}
                for r in read_csv(get(m["performance"]).text, {"vendor", "po", "promised_date", "actual_date"}, "vendor_performance")]
        steps["vendor_discovery"] = discover_vendors(get(m["suppliers"]), m["category"], exclude=set(m["bidders"]), history_rows=hist,
                                                     perf_rows=perf, region=m.get("region"), require_certs=m.get("require_certs", []), llm=llm)
    memo = [finding("memo:approval", "A purchase order needs a person's approval. This memo recommends and does not order.", "needs_approval", 1.0, [],
                    "a person approves or rejects the award")]
    if rec:
        parts = [f"Recommended: {rec} at {next(b for b in lv['bids'] if b['vendor'] == rec)['leveled_total']:,.0f} leveled."]
        cr = steps.get("compliance", {}).get(rec)
        if cr and cr["handoff"]["needed"]:
            parts.append("Spec items still open: " + ", ".join(cr["handoff"]["finding_ids"]))
        parts.append("Lead time check: " + leads[rec]["findings"][-1]["claim"])
        memo.append(finding("memo:recommendation", " ".join(parts), "recommended", lv["recommendation_confidence"], [],
                            "confidence below 0.5" if (lv["recommendation_confidence"] or 0) < 0.5 else None))
    memo += notes
    out_ineligible = {v: why for v, (ok, why) in eligibility.items() if not ok}
    for k in ("product_discovery", "vendor_discovery"):
        if k in steps:
            n = len(steps[k]["candidates"])
            top = steps[k]["candidates"][0] if n else None
            lead = (f" Best: {top['candidate']} ({top['status']})." if k == "product_discovery" else f" Top: {top['vendor']}. Pre-qualify before inviting.") if top else ""
            if k == "product_discovery" and "vendor_discovery" in steps and top:
                makers = [c["vendor"] for c in steps["vendor_discovery"]["candidates"] if top["candidate"].lower().startswith(c["vendor"].lower())]
                if makers:
                    lead += f" Its maker, {makers[0]}, is also in the supplier list."
            memo.append(finding(f"memo:{k}", f"{steps[k]['summary']}.{lead}", "info", 0.7, [], None))
    allr = [lv, risk] + [r for k in ("prequalification", "compliance", "lead_time") for r in steps.get(k, {}).values()]
    handoffs = sorted({fid for r in allr for fid in r["handoff"]["finding_ids"]} | {f["id"] for f in memo if f["handoff"]["needed"]})
    mem = report("award_memo", f"{m['name']}: " + (f"recommend {rec}" if rec else "no recommendation") + f"; {len(handoffs)} items for a person",
                 memo, recommended=rec, ineligible=out_ineligible, handoff_ids=handoffs, steps=steps, as_of=str(as_of))
    mem["discovery_followups"] = sorted(f["id"] for k in ("product_discovery", "vendor_discovery") if k in steps for f in steps[k]["findings"] if f["handoff"]["needed"])
    mem["vendor_questions"] = vendor_questions(mem)
    mem["grounding"] = verify_grounding(mem, docs)
    mem["models_used"] = ([{"name": llm.name, "backend": type(llm).__name__,
                            "role": "reads documents whose layout the rules do not know; output checked against the text"}] if llm else [])
    return mem


def render_text(mem):
    L = [mem["summary"], ""]
    for v, why in mem["ineligible"].items():
        L.append(f"OUT  {v}: {why}")
    lv = mem["steps"]["bid_leveling"]
    L.append("")
    for b in lv["bids"]:
        tag = "OUT" if not b["eligible"] else f"#{b.get('rank', '-')}"
        n = lambda x: f"{x:>12,.0f}" if x is not None else f"{'not read':>12}"
        lw = f"{b['lead_weeks']:g} wk" if b["lead_weeks"] is not None else "not stated"
        L.append(f"{tag:4} {b['vendor']:22} quoted {n(b['quoted_total'])}  leveled {n(b['leveled_total'])}  lead {lw}")
    L.append("")
    for f in mem["findings"]:
        L.append(f"[{f['status']}] {f['claim']}")
    if mem.get("vendor_questions"):
        L.append("")
        L.append("Questions to send back, by vendor:")
        for v, qs in mem["vendor_questions"].items():
            L.append(f"  {v}: {len(qs)}")
            for q in qs[:3]:
                L.append(f"    - {q['question'][:150]}")
    pdv = mem["steps"].get("product_discovery")
    if pdv:
        L.append("")
        L.append("Equivalent products, from the supplied datasheets only:")
        for c in pdv["candidates"]:
            L.append(f"  {c['status']:11} {c['candidate']}  ({c['complies']} comply, {c['deviates']} deviate, {c['not_stated']} not stated)")
    vd = mem["steps"].get("vendor_discovery")
    if vd:
        L.append("")
        L.append("Other suppliers from the supplied list, ranked on evidence (pre-qualify before inviting):")
        for c in vd["candidates"]:
            L.append(f"  #{c['rank']} {c['vendor']}: " + "; ".join(c["evidence"]))
        if vd["skipped_unsourced"]:
            L.append("  not ranked, no source: " + ", ".join(vd["skipped_unsourced"]))
    L.append("")
    L.append("Delivery risk, highest first:")
    for r in mem["steps"]["delivery_risk"]["ranking"]:
        L.append(f"  {r['level']:6} {r['p_late']:.0%}  {r['item']} ({r['vendor']}), {r['downstream_activities']} activities wait")
    L.append("")
    g = mem["grounding"]
    L.append(f"Grounding: {g['sources_checked']} sources checked, {len(g['failures'])} failures. Models used: {', '.join(m['name'] for m in mem['models_used']) or 'none'}.")
    L.append(f"For a person ({len(mem['handoff_ids'])}): " + ", ".join(mem["handoff_ids"]))
    return "\n".join(L)
