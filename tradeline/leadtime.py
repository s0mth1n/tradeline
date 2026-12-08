"""Lead time prediction: an honest range (P10, P50, P90) from past orders, with the basis and sample size shown."""
import csv
import io

from .common import finding, median, parse_date, quantile, report, source, Doc
from .extract import llm_read_history

MIN_VENDOR = 5
MIN_CATEGORY = 5


def read_history(text):
    rows = []
    rd = csv.DictReader(io.StringIO(text))
    need = {"category", "vendor", "order_date", "received_date"}
    if not rd.fieldnames or not need <= set(rd.fieldnames):
        raise ValueError(f"history needs columns {sorted(need)}")
    for n, r in enumerate(rd, 2):
        days = (parse_date(r["received_date"]) - parse_date(r["order_date"])).days
        if days <= 0:
            raise ValueError(f"history row {n}: received before ordered")
        rows.append({"category": r["category"].strip().lower(), "vendor": r["vendor"].strip(), "weeks": days / 7, "row": n})
    return rows


def read_history_any(text, llm=None):
    """CSV history first. When the history is prose (a contract log, meeting notes) and a model is available,
    the model points at the order phrases and the weeks are computed from the document's own dates."""
    try:
        return read_history(text)
    except ValueError:
        if llm is None:
            raise
    return llm_read_history(Doc("history", text), llm)[0]


def pick_samples(rows, category, vendor=None):
    cat = category.strip().lower()
    cat_rows = [r for r in rows if r["category"] == cat]
    if vendor:
        v = [r for r in cat_rows if r["vendor"] == vendor]
        if len(v) >= MIN_VENDOR:
            return v, f"{len(v)} past orders of this vendor in this category"
    if len(cat_rows) >= MIN_CATEGORY:
        return cat_rows, f"{len(cat_rows)} past orders in this category, all vendors" + (" (too few for this vendor)" if vendor else "")
    return None, "too few past orders to predict"


WIDEN = 1.7  # past samples are few, so the raw P10 and P90 are too tight. Calibrated by bench/calibrate_widen.py
             # (leave-one-out over a seeded synthetic history); the numbers and the method are disclosed in the README.


def summarize(samples, widen=WIDEN):
    s = sorted(r["weeks"] for r in samples)
    m = quantile(s, 0.5)
    return {"p10": round(max(m + (quantile(s, 0.1) - m) * widen, 0.5), 1), "p50": round(m, 1),
            "p90": round(m + (quantile(s, 0.9) - m) * widen, 1), "n": len(s)}


def predict_lead_time(rows, category, vendor=None, history_name="leadtime_history.csv", promised_weeks=None):
    samples, basis = pick_samples(rows, category, vendor)
    if samples is None:
        f = finding(f"leadtime:{vendor or category}", f"No prediction for {category}: {basis}", "no_prediction", 0.0, [],
                    "not enough history: a person gives a lead time or asks the vendor")
        return report("lead_time", f.get("claim"), [f], range=None)
    rng = summarize(samples)
    srcs = [source(Doc(history_name, ""), 1, r["row"], f"{r['category']},{r['vendor']}") for r in samples[:3]]
    n = rng["n"]
    conf = round(min(0.8, 0.3 + 0.05 * n), 2)
    claim = f"{category}: P10 {rng['p10']} / P50 {rng['p50']} / P90 {rng['p90']} weeks from {basis}"
    fs = [finding(f"leadtime:{vendor or category}", claim, "predicted", conf, srcs,
                  "small sample: treat the range as rough" if n < 8 else None, range=rng, basis=basis)]
    if promised_weeks is not None:
        late = sum(1 for r in samples if r["weeks"] > promised_weeks) / n
        st = "plausible" if promised_weeks >= rng["p50"] else "optimistic" if promised_weeks >= rng["p10"] else "very_optimistic"
        fs.append(finding(f"leadtime:{vendor or category}:promise",
                          f"Promised {promised_weeks:g} weeks is {st}: {late:.0%} of comparable past orders took longer", st,
                          conf, srcs, "the promise sits below the typical range: a person asks how the vendor will keep it" if st != "plausible" else None))
    return report("lead_time", claim, fs, range=rng, basis=basis)


def backtest(rows, widen=WIDEN):
    """Leave one out: predict each past order from the rest and see whether it fell inside P10 to P90."""
    hits = n = 0
    errs = []
    for i, r in enumerate(rows):
        rest = rows[:i] + rows[i + 1:]
        samples, _ = pick_samples(rest, r["category"], r["vendor"])
        if samples is None:
            continue
        rng = summarize(samples, widen)
        n += 1
        hits += rng["p10"] <= r["weeks"] <= rng["p90"]
        errs.append(abs(r["weeks"] - rng["p50"]))
    return {"orders_tested": n, "inside_p10_p90": hits, "coverage": round(hits / n, 3) if n else None,
            "target_coverage": 0.8, "widen": widen, "median_abs_error_weeks": round(median(errs), 2) if errs else None,
            "note": "synthetic history: shows the method, not real-world accuracy"}
