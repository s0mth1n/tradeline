"""The decision log. A person records approve or reject on a memo; nothing here places an order.

Entries are append-only and hash-chained (each carries the hash of the one before), and each carries a digest of the
exact memo it was made on, so a later edit of either is detectable. Approving a memo that still has open items needs
every open item that concerns a vendor still in the race named in --ack, so a yes cannot skip what the memo handed to a person.

This is a command line tool for people. The MCP server exposes only verification, so an agent cannot approve."""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone


def digest(mem):
    return hashlib.sha256(json.dumps(mem, sort_keys=True, default=str).encode()).hexdigest()


def _hash(entry):
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def read_log(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def verify_log(path):
    prev, bad = "0" * 64, []
    entries = read_log(path)
    for i, e in enumerate(entries):
        if e.get("prev") != prev or e.get("hash") != _hash(e):
            bad.append(i)
        prev = e.get("hash")
    return {"entries": len(entries), "intact": not bad, "broken_at": bad}


def record(path, mem, decision, by, note="", ack=(), now=None):
    if decision not in ("approve", "reject"):
        raise ValueError("decision must be approve or reject")
    if not by or not by.strip():
        raise ValueError("a name is required: who is deciding")
    if not verify_log(path)["intact"]:
        raise ValueError("the existing log fails verification: it was changed after it was written")
    out = set(mem.get("ineligible", {}))
    # Items about a vendor that is already out of the race are not asked of the approver.
    open_ids = {i for i in mem.get("handoff_ids", []) if i != "memo:approval" and not any(v in i for v in out)}
    if decision == "approve":
        if not mem.get("recommended"):
            raise ValueError("the memo recommends no vendor, so there is nothing to approve")
        missing = sorted(open_ids - set(ack))
        if missing:
            raise ValueError("approving needs each open item acknowledged; not acknowledged: " + ", ".join(missing))
    entries = read_log(path)
    e = {"seq": len(entries) + 1, "at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"), "decision": decision, "by": by.strip(),
         "vendor": mem.get("recommended"), "memo": mem.get("summary"), "memo_sha256": digest(mem), "acknowledged": sorted(set(ack) & open_ids),
         "open_items_at_decision": sorted(open_ids), "note": note, "prev": entries[-1]["hash"] if entries else "0" * 64,
         "places_order": False}
    e["hash"] = _hash(e)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(e) + "\n")
    return e


def main(argv=None):
    from .pipeline import run_package
    ap = argparse.ArgumentParser(prog="python -m tradeline.decide", description=__doc__.split("\n")[0])
    ap.add_argument("package")
    ap.add_argument("decision", choices=["approve", "reject", "verify"])
    ap.add_argument("--by", default="")
    ap.add_argument("--note", default="")
    ap.add_argument("--ack", nargs="*", default=[], help="open item ids you have looked at")
    ap.add_argument("--log", default=None)
    a = ap.parse_args(argv)
    log = a.log or os.path.join(a.package, "decisions.jsonl")
    if a.decision == "verify":
        print(json.dumps(verify_log(log)))
        return 0
    mem = run_package(a.package)
    try:
        e = record(log, mem, a.decision, a.by, a.note, a.ack)
    except ValueError as err:
        print("not recorded:", err, file=sys.stderr)
        return 1
    print(f"recorded #{e['seq']}: {e['decision']} {e['vendor']} by {e['by']}. No order was placed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
