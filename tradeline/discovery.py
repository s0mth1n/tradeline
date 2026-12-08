"""Product discovery and vendor discovery.

Both work only from records a person supplies, and cite the row or line each fact comes from. Neither ever invents a name.
That is deliberate: the brief penalizes invented vendors and products, and a language model asked to list suppliers
would invent them. What these specialists add is the work after the list exists: checking each candidate product
against the spec, and ranking each candidate supplier on evidence.

Product discovery: candidate datasheets (files a person collected from manufacturers) are checked against the spec with
the same compliance specialist. A candidate needs a declared source line to count as an equivalent.
Vendor discovery: a supplier list (CSV with a source column), plus the user's own history, ranked for one category.
Every discovered vendor still needs pre-qualification before an invitation: the output says so.
"""
import csv
import io
import re

from .common import finding, report, src_line, tokens, parse_date
from .compliance import check_compliance, read_requirements_any
from .extract import llm_read_suppliers, lookup

SOURCE = re.compile(r"^\s*source\s*:\s*(.+?)\s*$", re.I)
TITLE = re.compile(r"^\s*datasheet\s*:\s*(.+?)\s*$", re.I)


def read_candidate(doc):
    """Name and declared source come from the document's own lines. Returns (name, name_line, source_text, source_line)."""
    name = nline = srcv = sline = None
    for lt in doc.lines:
        m = TITLE.match(lt[2])
        if m and name is None:
            name, nline = m[1], lt
        m = SOURCE.match(lt[2])
        if m and srcv is None:
            srcv, sline = m[1], lt
    return name, nline, srcv, sline


def find_equivalents(spec_doc, catalog, exclude=(), llm=None):
    """catalog: file name -> Doc of a candidate datasheet. exclude: product names already considered."""
    if not catalog:
        raise ValueError("at least one candidate datasheet is required")
    reqs, _ = read_requirements_any(spec_doc, llm)
    if not reqs:
        raise ValueError("no requirements found: expected numbered lines containing 'shall'")
    fs, rows = [], []
    for fname, doc in catalog.items():
        name, nline, srcv, sline = read_candidate(doc)
        if not name and llm is not None:
            try:
                found, _ = lookup(doc, ["maker and model"], llm, "product datasheet")
            except ValueError:
                found = {}
            hit = found.get("maker and model")
            if hit:
                name, nline = hit[1].strip().rstrip(".,;:"), hit[0]
        if not name:
            fs.append(finding(f"equiv:{fname}", f"{fname}: no 'Datasheet: <maker, model>' title line, so the candidate cannot be named",
                              "unnamed", 0.0, [], "a person adds the maker and model from the manufacturer's own datasheet"))
            continue
        if name in exclude:
            continue
        cr = check_compliance(spec_doc, doc, name, llm)
        c = cr["counts"]
        bad = [f for f in cr["findings"] if f["status"] == "deviates"]
        open_ = [f for f in cr["findings"] if f["status"] in ("missing", "uncertain")]
        exc = [f for f in cr["findings"] if f["status"] == "declared_exception"]
        srcs = [src_line(doc, nline)] + ([src_line(doc, sline)] if sline else [])
        if bad:
            st, conf = "falls_short", 0.9
            why = "falls short: " + "; ".join(f["claim"] for f in bad)
            hand = None
            srcs += [s for f in bad for s in f["sources"]][:6]
        elif not srcv:
            st, conf = "unsourced", 0.3
            why = "meets every stated requirement it covers, but the file declares no source, so it is not offered as an equivalent"
            hand = "a person finds where this datasheet came from before anyone relies on it"
        elif open_ or exc:
            st, conf = "possible", 0.6
            why = (f"no deviations; {len(open_)} requirements not stated" + (f" and {len(exc)} declared exceptions" if exc else "") +
                   ": " + "; ".join(f["claim"] for f in open_ + exc)[:300])
            hand = "ask the manufacturer for the missing items; an engineer of record approves any substitution"
            srcs += [s for f in open_ + exc for s in f["sources"]][:6]
        else:
            st, conf = "equivalent", 0.8
            why = f"meets all {c['complies']} spec requirements as the manufacturer's datasheet states them"
            hand = "an engineer of record approves any substitution; the datasheet is the maker's own claim and was not independently tested"
        rows.append({"candidate": name, "status": st, "complies": c["complies"], "deviates": c["deviates"], "not_stated": c["missing"] + c["uncertain"],
                     "declared_source": srcv, "file": fname})
        fs.append(finding(f"equiv:{name}", f"{name}: {why}", st, conf, srcs, hand))
    order = {"equivalent": 0, "possible": 1, "unsourced": 2, "falls_short": 3}
    rows.sort(key=lambda r: (order[r["status"]], r["deviates"], r["not_stated"]))
    n_eq = sum(1 for r in rows if r["status"] == "equivalent")
    return report("product_discovery", f"{len(rows)} candidate products checked against {len(reqs)} requirements; {n_eq} equivalent",
                  fs, candidates=rows)


def read_suppliers(doc):
    rd = csv.DictReader(io.StringIO("\n".join(l[2] for l in doc.lines)))
    need = {"vendor", "category", "source"}
    if not rd.fieldnames or not need <= set(rd.fieldnames):
        raise ValueError(f"suppliers needs columns {sorted(need)}")
    out = []
    for r in rd:
        r["_line"] = next(lt for lt in doc.lines if lt[1] == rd.line_num)
        out.append(r)
    return out


def split(s):
    return [x.strip().lower() for x in re.split(r"[;|]", s or "") if x.strip()]


def read_suppliers_any(doc, llm=None):
    try:
        return read_suppliers(doc), []
    except ValueError:
        if llm is None:
            raise
    try:
        return llm_read_suppliers(doc, llm)
    except ValueError:
        return [], ["supplier list could not be read"]


def discover_vendors(suppliers_doc, category, exclude=(), history_rows=(), perf_rows=(), region=None, require_certs=(), llm=None):
    """perf_rows: [{vendor, slip_days}] from the user's own purchase history. history_rows: lead time history rows."""
    cat = category.strip().lower()
    excl = {e.lower() for e in exclude}
    fs, rows, skipped = [], [], []
    seen = set()
    supplier_rows, rejected = read_suppliers_any(suppliers_doc, llm)
    if rejected:
        fs.append(finding(f"model:suppliers:rejected",
                          "Dropped model output that was not in the supplier list word for word: " + "; ".join(rejected[:10]),
                          "rejected_model_output", 0.9, [], "a person reads these records by hand"))
    for r in supplier_rows:
        v = (r["vendor"] or "").strip()
        src = src_line(suppliers_doc, r["_line"])
        if not v:
            continue
        if not (r["source"] or "").strip():
            skipped.append(v)
            fs.append(finding(f"vendor:{v}:unsourced", f"{v}: listed with no source, so it is not ranked", "unsourced", 0.0, [src],
                              "a person finds where this record came from or drops it"))
            continue
        if v.lower() in excl or v.lower() in seen:
            continue
        seen.add(v.lower())
        if cat not in split(r["category"]):
            continue
        ev, score, srcs = [f"supplies {cat} (supplier list)"], 1.0, [src]
        regs = split(r.get("region"))
        if region and regs:
            if region.lower() in regs:
                score += 0.5
                ev.append(f"serves {region}")
            else:
                ev.append(f"list does not show {region}")
        certs = set(split(r.get("certifications")))
        miss = [c for c in (x.lower() for x in require_certs) if c not in certs]
        if require_certs:
            if miss:
                score -= 0.5 * len(miss)
                ev.append("no listed " + ", ".join(miss))
            else:
                score += 0.5
                ev.append("lists " + ", ".join(sorted(set(x.lower() for x in require_certs))))
        samples = [h for h in history_rows if h["vendor"].lower() == v.lower() and h["category"] == cat]
        if samples:
            score += min(len(samples), 5) * 0.1
            ev.append(f"{len(samples)} past {cat} orders in the user's own history")
        slips = [p["slip_days"] for p in perf_rows if p["vendor"].lower() == v.lower()]
        if slips:
            late = sum(1 for s in slips if s > 0)
            score += 0.5 * (1 - late / len(slips))
            ev.append(f"{len(slips)} past POs, {late} late")
        conf = 0.4 + 0.1 * (len(ev) - 1)
        conf = min(conf, 0.7)
        rows.append({"vendor": v, "score": round(score, 2), "evidence": ev, "source": r["source"].strip(), "confidence": round(conf, 2)})
        fs.append(finding(f"vendor:{v}", f"{v}: " + "; ".join(ev) + f". Listed source: {r['source'].strip()}", "candidate", conf, srcs,
                          "pre-qualify before inviting: the list is a lead, not a clearance"))
    rows.sort(key=lambda x: (-x["score"], x["vendor"]))
    for i, x in enumerate(rows, 1):
        x["rank"] = i
    return report("vendor_discovery", f"{len(rows)} candidate suppliers for {cat}; {len(skipped)} skipped for no source", fs,
                  candidates=rows, skipped_unsourced=skipped, next_step="prequalify_vendor")
