"""Questions to send back to each vendor. The practitioners we read about level bids with a scope sheet and then phone
the vendor about each gap. This turns every open, vendor-specific finding into one question that carries the finding's
own source lines. Vendors already out of the race get none. Nothing here is new information: the wording is a fixed prefix per finding status plus the claim."""

PREFIX = {
    "missing": "The datasheet does not state this. Please state it.",
    "gap": "Please confirm whether this is included and give a price.",
    "imputed": "Please confirm whether this is included and give a price.",
    "ambiguous": "Please say which line covers this scope item.",
    "condition": "Please say how far this condition can change the price.",
    "expired": "Please refresh the price, the validity has run out.",
    "arithmetic": "Please confirm which figure is right.",
    "unchecked": "Please send a datasheet.",
    "uncertain": "Please give this as a plain number with a unit.",
    "unit_mismatch": "Please give this in the unit the spec uses.",
    "included": "Please confirm in writing that this is included at no charge.",
    "deviates": "Please confirm the deviation or send an offer that meets the spec.",
    "flag": "Please explain this or send the current record.",
    "rejected_model_output": "Please resend the bid in a clean table.",
}


def vendor_questions(mem):
    out = {}

    out_of_race = set(mem.get("ineligible", {}))

    def add(vendor, f):
        if vendor in out_of_race or not f["handoff"]["needed"]:
            return
        q = {"finding_id": f["id"], "question": f"{PREFIX.get(f['status'], 'Please clarify.')} {f['claim']}", "sources": f["sources"]}
        out.setdefault(vendor, []).append(q)

    steps = mem["steps"]
    for key in ("compliance", "prequalification"):
        for v, r in steps.get(key, {}).items():
            for f in r["findings"]:
                add(v, f)
    for f in steps["bid_leveling"]["findings"]:
        parts = f["id"].split(":")
        if parts[0] == "level" and len(parts) > 2 and parts[1] in {b["vendor"] for b in steps["bid_leveling"]["bids"]}:
            add(parts[1], f)
    for f in mem["findings"]:
        if f["status"] == "unchecked" and ":" in f["id"]:
            add(f["id"].split(":")[1], f)
    return out
