"""MCP server (stdio, JSON-RPC 2.0). Every tool takes structured input and returns the shared Report format.
Documents are passed as text, so the server never reads files except through run_package, which stays inside one folder."""
import json
import os
import sys

from .common import Doc, docs_from, parse_date
from .compliance import check_compliance
from .leadtime import predict_lead_time, read_history_any
from .leveling import level_bids
from .pipeline import run_package, verify_grounding
from .discovery import discover_vendors, find_equivalents
from .llm import maybe_llm
from .prequal import prequalify
from .risk import assess_risk

_SHARED = {"tried": False, "llm": None}


def shared_llm():
    """One model per server process, loaded on first use. None when no backend is configured."""
    if not _SHARED["tried"]:
        _SHARED["llm"] = maybe_llm()
        _SHARED["tried"] = True
    return _SHARED["llm"]

STR = {"type": "string"}
DOCS = {"type": "object", "additionalProperties": STR, "description": "document name -> full text"}
MAX_BYTES = 2_000_000


def need(p, name, typ):
    if not isinstance(p.get(name), typ):
        raise ValueError(f"{name} is required and must be {typ.__name__}")
    return p[name]


def text_doc(p, name):
    t = need(p, name, str)
    if len(t) > MAX_BYTES:
        raise ValueError(f"{name} is too large")
    return Doc(name, t)


def t_level(p):
    bids = docs_from(need(p, "bids", dict))
    elig = {k: (bool(v.get("eligible", True)), v.get("reason")) for k, v in (p.get("eligibility") or {}).items()}
    return level_bids(text_doc(p, "rfq"), bids, elig, parse_date(p["as_of"]) if p.get("as_of") else None, shared_llm())


def t_comply(p):
    return check_compliance(text_doc(p, "spec"), text_doc(p, "datasheet"), p.get("vendor"), shared_llm())


def t_prequal(p):
    return prequalify(need(p, "vendor", str), text_doc(p, "evidence"), need(p, "criteria", dict), shared_llm())


def t_lead(p):
    pw = p.get("promised_weeks")
    if pw is not None and (isinstance(pw, bool) or not isinstance(pw, (int, float)) or not 0 < pw < 520):
        raise ValueError("promised_weeks must be a number from 0 to 520")
    return predict_lead_time(read_history_any(need(p, "history_csv", str), shared_llm()), need(p, "category", str), p.get("vendor"),
                             "history_csv", pw)


def t_risk(p):
    h = read_history_any(need(p, "history_csv", str), shared_llm())
    return assess_risk(need(p, "schedule_csv", str), p.get("pos_csv"), h, need(p, "performance_csv", str),
                       parse_date(need(p, "as_of", str)), p.get("awards") or {}, "schedule_csv")


def t_package(p):
    path = need(p, "path", str)
    if not os.path.isdir(path):
        raise ValueError("path must be a folder that holds package.json")
    return run_package(path, shared_llm())


def t_equiv(p):
    return find_equivalents(text_doc(p, "spec"), docs_from(need(p, "catalog", dict)), set(p.get("exclude") or []), shared_llm())


def t_vendors(p):
    hist = read_history_any(p["history_csv"], shared_llm()) if p.get("history_csv") else []
    perf = []
    if p.get("performance_csv"):
        from .risk import read_csv
        perf = [{"vendor": r["vendor"].strip(), "slip_days": (parse_date(r["actual_date"]) - parse_date(r["promised_date"])).days}
                for r in read_csv(p["performance_csv"], {"vendor", "po", "promised_date", "actual_date"}, "performance_csv")]
    return discover_vendors(text_doc(p, "suppliers_csv"), need(p, "category", str), set(p.get("exclude") or []), hist, perf,
                            p.get("region"), p.get("require_certs") or [], shared_llm())


def t_verify(p):
    docs = docs_from(need(p, "documents", dict))
    return verify_grounding(need(p, "result", dict), docs)


TOOLS = {
    "level_bids": ("Level bids on one scope, price gaps from other bids, rank, with sources and confidence.", t_level,
                   {"required": ["rfq", "bids"], "properties": {"rfq": STR, "bids": DOCS, "eligibility": {"type": "object"}, "as_of": STR}}),
    "check_compliance": ("Check a datasheet against numbered 'shall' spec lines: complies, deviates, missing or uncertain.", t_comply,
                         {"required": ["spec", "datasheet"], "properties": {"spec": STR, "datasheet": STR, "vendor": STR}}),
    "prequalify_vendor": ("Pass, flag or fail scorecard from vendor evidence and a criteria object.", t_prequal,
                          {"required": ["vendor", "evidence", "criteria"], "properties": {"vendor": STR, "evidence": STR, "criteria": {"type": "object"}}}),
    "predict_lead_time": ("P10, P50, P90 lead time in weeks from order history CSV; hands off when history is thin.", t_lead,
                          {"required": ["history_csv", "category"], "properties": {"history_csv": STR, "category": STR, "vendor": STR, "promised_weeks": {"type": "number"}}}),
    "assess_delivery_risk": ("Chance each item arrives late, ranked by downstream impact.", t_risk,
                             {"required": ["schedule_csv", "history_csv", "performance_csv", "as_of"],
                              "properties": {"schedule_csv": STR, "pos_csv": STR, "history_csv": STR, "performance_csv": STR, "as_of": STR, "awards": {"type": "object"}}}),
    "find_equivalents": ("Check candidate product datasheets, supplied by the caller, against a spec. Never names a product that was not supplied.", t_equiv,
                         {"required": ["spec", "catalog"], "properties": {"spec": STR, "catalog": DOCS, "exclude": {"type": "array", "items": STR}}}),
    "discover_vendors": ("Rank candidate suppliers from a supplied list (CSV with a source column) and the caller's own history. Never names a vendor that was not supplied.",
                         t_vendors, {"required": ["suppliers_csv", "category"], "properties": {
                             "suppliers_csv": STR, "category": STR, "exclude": {"type": "array", "items": STR}, "history_csv": STR,
                             "performance_csv": STR, "region": STR, "require_certs": {"type": "array", "items": STR}}}),
    "run_package": ("Run the whole suite on a package folder and return the award memo.", t_package,
                    {"required": ["path"], "properties": {"path": STR}}),
    "verify_grounding": ("Check that every source excerpt in a result appears word for word in the named document.", t_verify,
                         {"required": ["result", "documents"], "properties": {"result": {"type": "object"}, "documents": DOCS}}),
}


def handle(msg):
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request: expected an object"}}
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:
        return None
    if method == "initialize":
        res = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "tradeline", "version": "0.1"}}
    elif method == "tools/list":
        res = {"tools": [{"name": k, "description": d, "inputSchema": {"type": "object", **s}} for k, (d, _, s) in TOOLS.items()]}
    elif method == "tools/call":
        params = msg.get("params")
        if not isinstance(params, dict):
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "params must be an object"}}
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in TOOLS or not isinstance(args, dict):
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool or bad arguments: {name}"}}
        try:
            out = TOOLS[name][1](args)
            res = {"content": [{"type": "text", "text": json.dumps(out)}], "structuredContent": out, "isError": False}
        except (ValueError, KeyError, TypeError, json.JSONDecodeError, OSError) as e:
            res = {"content": [{"type": "text", "text": f"input error: {e}"}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": res}


def main():
    for line in sys.stdin:
        if line.strip():
            try:
                reply = handle(json.loads(line))
            except json.JSONDecodeError:
                reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
            if reply:
                sys.stdout.write(json.dumps(reply) + "\n")
                sys.stdout.flush()


if __name__ == "__main__":
    main()
