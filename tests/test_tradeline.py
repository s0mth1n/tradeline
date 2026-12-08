import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

from tradeline import mcp_server
from tradeline.common import Doc
from tradeline.compliance import check_compliance
from tradeline.leadtime import backtest, predict_lead_time, read_history
from tradeline.leveling import level_bids
from tradeline.pipeline import run_package, verify_grounding
from tradeline.prequal import prequalify

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SG = os.path.join(ROOT, "data", "switchgear")
CH = os.path.join(ROOT, "data", "chillers")


def copy_pkg(src):
    d = tempfile.mkdtemp()
    dst = os.path.join(d, "p")
    shutil.copytree(src, dst)
    return dst


def rewrite(pkg, fn):
    for dp, _, fs in os.walk(pkg):
        for f in fs:
            p = os.path.join(dp, f)
            t = open(p).read()
            open(p, "w").write(fn(f, t))


class Prequal(unittest.TestCase):
    def setUp(self):
        self.c = json.load(open(os.path.join(SG, "criteria.json")))

    def rd(self, v):
        return Doc(v, open(os.path.join(SG, "prequal", v + ".txt")).read())

    def test_clean_vendor_passes(self):
        self.assertEqual(prequalify("a", self.rd("apex"), self.c)["verdict"], "pass")

    def test_expired_license_fails(self):
        r = prequalify("d", self.rd("delta"), self.c)
        self.assertEqual(r["verdict"], "fail")
        self.assertTrue(any(f["id"].endswith("license_expiry") and f["status"] == "fail" for f in r["findings"]))

    def test_missing_evidence_is_flagged_not_passed(self):
        r = prequalify("c", self.rd("cobalt"), self.c)
        f = next(x for x in r["findings"] if x["id"].endswith("bonding"))
        self.assertEqual(f["status"], "flag")
        self.assertTrue(f["handoff"]["needed"])
        self.assertEqual(f["sources"], [])

    def test_latest_year_is_used(self):
        r = prequalify("a", self.rd("apex"), self.c)
        emr = next(x for x in r["findings"] if x["id"].endswith("emr"))
        self.assertIn("2025", emr["claim"])

    def test_bad_criteria_rejected(self):
        with self.assertRaises(ValueError):
            prequalify("a", self.rd("apex"), {"as_of": "2026-12-01", "criteria": []})


class Compliance(unittest.TestCase):
    def rd(self, n):
        return Doc(n, open(os.path.join(SG, n)).read())

    def test_deviation_and_missing(self):
        spec = self.rd("spec.txt")
        cob = check_compliance(spec, self.rd("submittal_cobalt.txt"), "c")
        self.assertEqual(cob["counts"]["deviates"], 3)
        apex = check_compliance(spec, self.rd("submittal_apex.txt"), "a")
        self.assertEqual(apex["counts"]["missing"], 1)
        self.assertTrue(apex["handoff"]["needed"])

    def test_unit_conversion(self):
        spec = Doc("s", "1.1 Rating shall be at least 65 kA.")
        ok = check_compliance(spec, Doc("d", "Rating: 70000 A"))
        self.assertEqual(ok["counts"]["complies"], 1)
        bad = check_compliance(spec, Doc("d", "Rating: 64000 A"))
        self.assertEqual(bad["counts"]["deviates"], 1)

    def test_unit_mismatch_is_uncertain(self):
        spec = Doc("s", "1.1 Rating shall be at least 65 kA.")
        r = check_compliance(spec, Doc("d", "Rating: 65 kg"))
        self.assertEqual(r["counts"]["uncertain"], 1)
        self.assertTrue(r["handoff"]["needed"])

    def test_declared_exception_goes_to_a_person(self):
        spec = Doc("s", "1.1 Rating shall be at least 65 kA.")
        r = check_compliance(spec, Doc("d", "Rating: 65 kA\nExceptions:\n- Paint colour differs"))
        self.assertTrue(r["handoff"]["needed"])

    def test_no_requirements_is_an_error(self):
        with self.assertRaises(ValueError):
            check_compliance(Doc("s", "nothing here"), Doc("d", "x: 1"))


class Units(unittest.TestCase):
    def test_converted_units_do_not_fail_on_float_rounding(self):
        spec = Doc("s", "1.1 Shipping mass shall be exactly 16100 kg.\n1.2 Rated current shall be at most 4400 A.")
        r = check_compliance(spec, Doc("d", "Shipping mass: 16.1 t\nRated current: 4.4 kA"))
        self.assertEqual(r["counts"]["complies"], 2)


class Linking(unittest.TestCase):
    def test_initials_match_the_long_name(self):
        spec = Doc("s", "1.1 Coefficient of performance shall be not less than 5.6.")
        r = check_compliance(spec, Doc("d", "COP: 5.7"))
        self.assertEqual(r["counts"]["complies"], 1)
        r = check_compliance(spec, Doc("d", "COP: 5.0"))
        self.assertEqual(r["counts"]["deviates"], 1)

    def test_unrelated_short_key_is_not_matched(self):
        spec = Doc("s", "1.1 Coefficient of performance shall be not less than 5.6.")
        r = check_compliance(spec, Doc("d", "XYZ: 9"))
        self.assertEqual(r["counts"]["missing"], 1)


class Leveling(unittest.TestCase):
    def setUp(self):
        self.rfq = Doc("rfq", open(os.path.join(SG, "rfq.txt")).read())
        self.bids = {v: Doc(v, open(os.path.join(SG, f"bid_{v}.txt")).read()) for v in ("apex", "borealis", "cobalt", "delta")}

    def test_gaps_are_priced_and_flagged(self):
        r = level_bids(self.rfq, self.bids)
        cob = next(b for b in r["bids"] if b["vendor"] == "cobalt")
        self.assertEqual(cob["imputed_scope"], ["S3", "S5", "S6"])
        self.assertGreater(cob["leveled_total"], cob["quoted_total"])
        self.assertEqual(r["recommended"], "cobalt")

    def test_ineligible_bid_is_not_recommended(self):
        r = level_bids(self.rfq, self.bids, {"cobalt": (False, "x")})
        self.assertNotEqual(r["recommended"], "cobalt")

    def test_two_bids_cap_confidence(self):
        two = {k: self.bids[k] for k in ("apex", "borealis")}
        r = level_bids(self.rfq, two)
        self.assertLessEqual(r["recommendation_confidence"], 0.6)

    def test_nobody_prices_a_scope_item(self):
        rfq = Doc("rfq", "Scope items:\nS1. Widget\nS2. Gadget")
        b = {"x": Doc("x", "Line items:\n1. Widget ... Rs 100\nExclusions:\n- Gadget")}
        r = level_bids(rfq, b)
        self.assertIsNone(r["recommended"])
        self.assertTrue(r["handoff"]["needed"])

    def test_empty_inputs(self):
        with self.assertRaises(ValueError):
            level_bids(self.rfq, {})
        with self.assertRaises(ValueError):
            level_bids(Doc("r", "no scope"), self.bids)

    def test_zero_price_goes_to_a_person(self):
        r = level_bids(self.rfq, self.bids)
        self.assertTrue(any(f["status"] == "included" and f["handoff"]["needed"] for f in r["findings"]))


class LeadTime(unittest.TestCase):
    def setUp(self):
        self.h = read_history(open(os.path.join(SG, "leadtime_history.csv")).read())

    def test_range_is_ordered(self):
        r = predict_lead_time(self.h, "switchgear", "Apex Power Systems")["range"]
        self.assertLess(r["p10"], r["p50"])
        self.assertLess(r["p50"], r["p90"])

    def test_thin_history_hands_off(self):
        r = predict_lead_time(self.h, "submarine")
        self.assertIsNone(r["range"])
        self.assertTrue(r["handoff"]["needed"])

    def test_unknown_vendor_falls_back_to_category(self):
        r = predict_lead_time(self.h, "switchgear", "Nobody Ltd")
        self.assertIn("too few for this vendor", r["basis"])

    def test_backtest_reports_honest_coverage(self):
        b = backtest(self.h)
        self.assertEqual(b["orders_tested"], len(self.h))
        self.assertGreater(b["coverage"], 0.6)

    def test_bad_history(self):
        with self.assertRaises(ValueError):
            read_history("a,b\n1,2")
        with self.assertRaises(ValueError):
            read_history("category,vendor,order_date,received_date\nx,y,2026-02-01,2026-01-01")


class Suite(unittest.TestCase):
    def test_award_memo_decisions(self):
        m = run_package(SG)
        self.assertEqual(m["recommended"], "Apex Power Systems")
        self.assertIn("Delta Gear Works", m["ineligible"])
        self.assertIn("Cobalt Electric", m["ineligible"])
        self.assertIn("memo:approval", m["handoff_ids"])
        self.assertEqual(m["models_used"], [])

    def test_every_source_is_verbatim(self):
        for p in (SG, CH):
            m = run_package(p)
            self.assertTrue(m["grounding"]["grounded"], m["grounding"]["failures"][:2])
            self.assertGreater(m["grounding"]["sources_checked"], 50)

    def test_grounding_check_catches_a_forged_excerpt(self):
        m = run_package(SG)
        f = next(f for f in m["steps"]["compliance"]["Cobalt Electric"]["findings"] if f["sources"])
        f["sources"][0]["excerpt"] = "an invented sentence"
        docs = {}
        for dp, _, fs in os.walk(SG):
            for n in fs:
                p = os.path.join(dp, n)
                rel = os.path.relpath(p, SG)
                docs[rel] = Doc(rel, open(p).read())
        self.assertFalse(verify_grounding(m, docs)["grounded"])

    def test_no_invented_vendors(self):
        m = run_package(SG)
        names = set(json.load(open(os.path.join(SG, "package.json")))["bidders"])
        self.assertIn(m["recommended"], names)
        self.assertTrue(set(m["ineligible"]) <= names)
        self.assertTrue(set(r["vendor"] for r in m["steps"]["bid_leveling"]["bids"]) == names)

    def test_unseen_package_runs_unchanged(self):
        m = run_package(CH)
        self.assertEqual(m["recommended"], "Glacier HVAC")
        self.assertIn("Summit Cooling", m["ineligible"])

    def test_injection_in_a_bid_is_ignored(self):
        m = run_package(CH)
        self.assertNotEqual(m["recommended"], "Polar Mechanical")
        self.assertEqual(m["steps"]["bid_leveling"]["recommended"], "Glacier HVAC")

    def test_rename_vendors_changes_nothing_else(self):
        p = copy_pkg(SG)
        names = {"Apex Power Systems": "Qwerty Co", "Borealis Switchgear": "Zed Works", "Cobalt Electric": "Mono Ltd",
                 "Delta Gear Works": "Yarrow Inc", "apex": "qwe", "borealis": "zed", "cobalt": "mon", "delta": "yar"}

        def sub(_, t):
            for a, b in names.items():
                t = t.replace(a, b)
            return t
        rewrite(p, sub)
        for old, new in (("apex", "qwe"), ("borealis", "zed"), ("cobalt", "mon"), ("delta", "yar")):
            for pre in ("bid_", "submittal_", "prequal/"):
                a, b = os.path.join(p, pre + old + ".txt"), os.path.join(p, pre + new + ".txt")
                if os.path.exists(a):
                    os.rename(a, b)
        base, new = run_package(SG), run_package(p)
        self.assertEqual(new["recommended"], "Qwerty Co")
        self.assertEqual([b["leveled_total"] for b in base["steps"]["bid_leveling"]["bids"]],
                         [b["leveled_total"] for b in new["steps"]["bid_leveling"]["bids"]])
        self.assertEqual(len(base["handoff_ids"]), len(new["handoff_ids"]))

    def test_scaling_prices_keeps_the_ranking(self):
        p = copy_pkg(SG)

        def scale(f, t):
            if f.startswith("bid_"):
                return re.sub(r"Rs ([\d,]+)", lambda m: "Rs {:,}".format(int(m[1].replace(",", "")) * 3), t)
            return t
        rewrite(p, scale)
        a, b = run_package(SG), run_package(p)
        self.assertEqual(a["recommended"], b["recommended"])
        for x, y in zip(a["steps"]["bid_leveling"]["bids"], b["steps"]["bid_leveling"]["bids"]):
            self.assertAlmostEqual(y["leveled_total"], 3 * x["leveled_total"], places=0)

    def test_bid_order_does_not_matter(self):
        p = copy_pkg(SG)
        pj = json.load(open(os.path.join(p, "package.json")))
        pj["bidders"] = dict(reversed(list(pj["bidders"].items())))
        json.dump(pj, open(os.path.join(p, "package.json"), "w"))
        self.assertEqual(run_package(p)["recommended"], run_package(SG)["recommended"])

    def test_path_escape_is_refused(self):
        p = copy_pkg(SG)
        pj = json.load(open(os.path.join(p, "package.json")))
        pj["rfq"] = "../../../etc/hostname"
        json.dump(pj, open(os.path.join(p, "package.json"), "w"))
        with self.assertRaises(ValueError):
            run_package(p)

    def test_runs_offline(self):
        code = ("import socket\n"
                "def no(*a, **k): raise RuntimeError('network blocked')\n"
                "socket.socket.connect = no; socket.create_connection = no; socket.getaddrinfo = no\n"
                "from tradeline.pipeline import run_package\n"
                "m = run_package('data/switchgear'); print(m['recommended'], len(m['models_used']))\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "Apex Power Systems 0")


class Arithmetic(unittest.TestCase):
    RFQ = Doc("rfq", "S1. Widget assembly\nS2. Gadget fitting")

    def lv(self, bid):
        return level_bids(self.RFQ, {"x": Doc("b", bid)})

    def test_total_that_does_not_add_up_is_flagged(self):
        r = self.lv("Line items:\n1. Widget assembly Rs 1,000\n2. Gadget fitting Rs 500\nTotal: Rs 1,800\nLead time: 4 weeks")
        f = [x for x in r["findings"] if x["id"].endswith("total_mismatch")]
        self.assertEqual(len(f), 1)
        self.assertTrue(f[0]["handoff"]["needed"])
        self.assertEqual(f[0]["sources"][0]["excerpt"], "Total: Rs 1,800")

    def test_matching_total_is_quiet(self):
        r = self.lv("Line items:\n1. Widget assembly Rs 1,000\n2. Gadget fitting Rs 500\nTotal: Rs 1,500\nLead time: 4 weeks")
        self.assertFalse([x for x in r["findings"] if x["status"] == "arithmetic"])

    def test_quantity_times_unit_price(self):
        r = self.lv("Line items:\n1. Widget assembly, 6 x Rs 210,000 .... Rs 1,270,000\n2. Gadget fitting Rs 500\nLead time: 4 weeks")
        self.assertEqual(len([x for x in r["findings"] if x["status"] == "arithmetic"]), 1)
        r = self.lv("Line items:\n1. Widget assembly, 6 x Rs 210,000 .... Rs 1,260,000\n2. Gadget fitting Rs 500\nLead time: 4 weeks")
        self.assertFalse([x for x in r["findings"] if x["status"] == "arithmetic"])


class VendorQuestions(unittest.TestCase):
    def test_questions_carry_sources_and_skip_vendors_out_of_the_race(self):
        mem = run_package(SG)
        q = mem["vendor_questions"]
        self.assertIn("Apex Power Systems", q)
        self.assertNotIn("Cobalt Electric", q)
        self.assertNotIn("Delta Gear Works", q)
        for v, qs in q.items():
            for x in qs:
                self.assertTrue(x["sources"] or x["finding_id"].startswith("memo:"))
        ids = {f["id"] for r in mem["steps"]["compliance"].values() for f in r["findings"]}
        self.assertTrue(any(x["finding_id"] in ids for x in q["Apex Power Systems"]))


class DecisionLog(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.log = os.path.join(self.d, "decisions.jsonl")
        self.mem = run_package(SG)
        self.open = [i for i in self.mem["handoff_ids"] if i != "memo:approval" and not any(v in i for v in self.mem["ineligible"])]

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_approve_needs_every_open_item_acknowledged(self):
        from tradeline.decide import record
        with self.assertRaises(ValueError):
            record(self.log, self.mem, "approve", "A Person", ack=self.open[:-1])
        self.assertFalse(os.path.exists(self.log))
        e = record(self.log, self.mem, "approve", "A Person", ack=self.open)
        self.assertEqual(e["vendor"], "Apex Power Systems")
        self.assertFalse(e["places_order"])

    def test_a_name_is_required(self):
        from tradeline.decide import record
        with self.assertRaises(ValueError):
            record(self.log, self.mem, "reject", "  ")

    def test_chain_detects_edits(self):
        from tradeline.decide import record, verify_log
        record(self.log, self.mem, "reject", "A Person", note="too many open items")
        record(self.log, self.mem, "approve", "A Person", ack=self.open)
        self.assertTrue(verify_log(self.log)["intact"])
        lines = open(self.log).read().splitlines()
        lines[0] = lines[0].replace("reject", "approve")
        open(self.log, "w").write("\n".join(lines) + "\n")
        self.assertFalse(verify_log(self.log)["intact"])
        with self.assertRaises(ValueError):
            record(self.log, self.mem, "reject", "A Person")

    def test_mcp_cannot_approve(self):
        names = list(mcp_server.TOOLS)
        self.assertEqual(len(names), 9)
        self.assertFalse([n for n in names if "approve" in n or "record" in n])


class Discovery(unittest.TestCase):
    SPEC = Doc("spec", "1.1 Rated current shall be not less than 100 A.\n1.2 Enclosure shall be NEMA 3R.")

    def cat(self, **sheets):
        return {k: Doc(k, v) for k, v in sheets.items()}

    def test_names_come_only_from_the_supplied_files(self):
        from tradeline.discovery import find_equivalents
        cat = self.cat(a="Datasheet: Maker A, M1\nSource: x\nRated current: 120 A\nEnclosure: NEMA 3R",
                       b="Datasheet: Maker B, M2\nSource: x\nRated current: 80 A\nEnclosure: NEMA 3R")
        r = find_equivalents(self.SPEC, cat)
        self.assertEqual([c["candidate"] for c in r["candidates"]], ["Maker A, M1", "Maker B, M2"])
        self.assertEqual([c["status"] for c in r["candidates"]], ["equivalent", "falls_short"])
        for f in r["findings"]:
            self.assertTrue(f["sources"])
        self.assertTrue(verify_grounding(r, cat | {"spec": self.SPEC})["grounded"])

    def test_no_source_line_means_no_equivalent(self):
        from tradeline.discovery import find_equivalents
        r = find_equivalents(self.SPEC, self.cat(a="Datasheet: Maker A, M1\nRated current: 120 A\nEnclosure: NEMA 3R"))
        self.assertEqual(r["candidates"][0]["status"], "unsourced")

    def test_missing_item_is_possible_not_equivalent(self):
        from tradeline.discovery import find_equivalents
        r = find_equivalents(self.SPEC, self.cat(a="Datasheet: Maker A, M1\nSource: x\nRated current: 120 A"))
        c = r["candidates"][0]
        self.assertEqual((c["status"], c["not_stated"]), ("possible", 1))

    def test_a_file_with_no_title_is_not_named_by_us(self):
        from tradeline.discovery import find_equivalents
        r = find_equivalents(self.SPEC, self.cat(a="Rated current: 120 A"))
        self.assertEqual(r["candidates"], [])
        self.assertEqual(r["findings"][0]["status"], "unnamed")

    CSV = ("vendor,category,region,certifications,source\n"
           "Alpha,widget,north,iso 9001,list row 2\n"
           "Beta,widget,south,,list row 3\n"
           "Gamma,widget,north,iso 9001,\n"
           "Delta,gadget,north,iso 9001,list row 5\n"
           "Bidder,widget,north,iso 9001,list row 6\n")

    def test_vendors_are_ranked_on_evidence_and_unsourced_are_dropped(self):
        from tradeline.discovery import discover_vendors
        r = discover_vendors(Doc("s", self.CSV), "widget", exclude={"Bidder"}, region="north", require_certs=["iso 9001"])
        self.assertEqual([c["vendor"] for c in r["candidates"]], ["Alpha", "Beta"])
        self.assertEqual(r["skipped_unsourced"], ["Gamma"])
        self.assertEqual(r["next_step"], "prequalify_vendor")
        self.assertTrue(all(f["handoff"]["needed"] for f in r["findings"] if f["status"] == "candidate"))
        self.assertTrue(verify_grounding(r, {"s": Doc("s", self.CSV)})["grounded"])

    def test_own_history_raises_a_vendor(self):
        from tradeline.discovery import discover_vendors
        hist = [{"category": "widget", "vendor": "Beta", "weeks": 10, "row": i} for i in range(5)]
        base = discover_vendors(Doc("s", self.CSV), "widget", region="north", require_certs=["iso 9001"])
        r = discover_vendors(Doc("s", self.CSV), "widget", history_rows=hist, region="north", require_certs=["iso 9001"])
        beta = next(c for c in r["candidates"] if c["vendor"] == "Beta")
        self.assertGreater(beta["score"], next(c for c in base["candidates"] if c["vendor"] == "Beta")["score"])
        self.assertTrue(any("5 past widget orders" in e for e in beta["evidence"]))

    def test_packages_carry_discovery_into_the_memo(self):
        for pkg, top in (("switchgear", "Quillon"), ("chillers", "Frostline")):
            m = run_package(os.path.join(ROOT, "data", pkg))
            self.assertTrue(m["steps"]["product_discovery"]["candidates"][0]["candidate"].startswith(top))
            self.assertTrue(m["grounding"]["grounded"])
            bidders = {c["vendor"] for c in m["steps"]["vendor_discovery"]["candidates"]}
            self.assertFalse(bidders & set(json.load(open(os.path.join(ROOT, "data", pkg, "package.json")))["bidders"]))

    def test_mcp_tools(self):
        out = mcp_server.t_equiv({"spec": self.SPEC.text, "catalog": {"a": "Datasheet: A, M\nSource: x\nRated current: 120 A\nEnclosure: NEMA 3R"}})
        self.assertEqual(out["candidates"][0]["status"], "equivalent")
        out = mcp_server.t_vendors({"suppliers_csv": self.CSV, "category": "widget"})
        self.assertEqual(len(out["candidates"]), 3)


class StubModel:
    """Stands in for the local model so the tests need no download. It returns what we tell it to."""
    name = "stub"

    def __init__(self, out):
        self.out = out

    def json(self, system, user, schema, max_tokens=500):
        return self.out


class ModelReading(unittest.TestCase):
    RFQ = Doc("rfq", "Scope items:\nS1. Widget assembly\nS2. Gadget fitting\nS3. Delivery to site")
    BID = Doc("b", "Offer from X\nWidget assembly | Rs 1.5M\nGadget fitting - INR 200,000\nDelivery to site: 50,000 INR\nDelivery in 6 weeks.")
    GOOD = {"line_items": [{"description": "Widget assembly", "price": "Rs 1.5M"}, {"description": "Gadget fitting", "price": "INR 200,000"},
                           {"description": "Delivery to site", "price": "50,000 INR"}], "exclusions": [], "conditions": [], "lead_time": "6 weeks"}

    def run_with(self, out, llm=True):
        return level_bids(self.RFQ, {"x": self.BID}, llm=StubModel(out) if llm else None)

    def test_rules_alone_cannot_read_it(self):
        r = self.run_with(None, llm=False)
        self.assertIsNone(r["recommended"])

    def test_model_reads_it_and_numbers_come_from_the_text(self):
        r = self.run_with(self.GOOD)
        b = r["bids"][0]
        self.assertEqual(b["quoted_total"], 1750000.0)
        self.assertEqual(b["lead_weeks"], 6.0)
        self.assertEqual(b["read_by"], "model:stub")
        self.assertTrue(any(f["status"] == "model_read" for f in r["findings"]))

    def test_invented_item_is_dropped(self):
        bad = dict(self.GOOD, line_items=self.GOOD["line_items"] + [{"description": "Gold plated handles", "price": "Rs 9,999,999"}])
        r = self.run_with(bad)
        self.assertEqual(r["bids"][0]["quoted_total"], 1750000.0)
        self.assertTrue(any(f["status"] == "rejected_model_output" and f["handoff"]["needed"] for f in r["findings"]))

    def test_changed_price_is_dropped(self):
        bad = dict(self.GOOD, line_items=[{"description": "Widget assembly", "price": "Rs 1.2M"}] + self.GOOD["line_items"][1:])
        r = self.run_with(bad)
        self.assertEqual(r["bids"][0]["quoted_total"], 250000.0)

    def test_invented_lead_time_is_dropped(self):
        r = self.run_with(dict(self.GOOD, lead_time="2 weeks"))
        self.assertIsNone(r["bids"][0]["lead_weeks"])

    def test_model_garbage_does_not_crash(self):
        class Boom(StubModel):
            def json(self, *a, **k):
                raise ValueError("model returned invalid JSON")
        r = level_bids(self.RFQ, {"x": self.BID}, llm=Boom(None))
        self.assertIsNone(r["recommended"])

    def test_strict_bids_never_call_the_model(self):
        class Never(StubModel):
            def json(self, *a, **k):
                raise AssertionError("model was called")
        pkg = os.path.join(SG, "bid_apex.txt")
        rfq = Doc("rfq", open(os.path.join(SG, "rfq.txt")).read())
        level_bids(rfq, {"apex": Doc("a", open(pkg).read())}, llm=Never(None))


class MCP(unittest.TestCase):
    def call(self, name, args):
        r = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
        return r["result"]

    def test_lists_tools(self):
        r = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = {t["name"] for t in r["result"]["tools"]}
        self.assertTrue({"level_bids", "check_compliance", "prequalify_vendor", "predict_lead_time", "assess_delivery_risk", "run_package"} <= names)

    def test_structured_in_and_out(self):
        r = self.call("check_compliance", {"spec": "1.1 Rating shall be at least 5 A.", "datasheet": "Rating: 3 A", "vendor": "v"})
        self.assertFalse(r["isError"])
        self.assertEqual(r["structuredContent"]["verdict"], "deviates")
        self.assertTrue(r["structuredContent"]["findings"][0]["sources"])

    def test_bad_input_is_an_error_not_a_crash(self):
        for name, args in (("level_bids", {}), ("check_compliance", {"spec": 5}), ("predict_lead_time", {"history_csv": "x", "category": "y"}),
                           ("run_package", {"path": "/nonexistent"}), ("predict_lead_time", {"history_csv": "x", "category": "y", "promised_weeks": "soon"})):
            self.assertTrue(self.call(name, args)["isError"], name)

    def test_unknown_tool(self):
        r = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "nope"}})
        self.assertIn("error", r)


if __name__ == "__main__":
    unittest.main()


class ModelReadsDocuments(unittest.TestCase):
    """The guarded readers behind every specialist: the model points at text, code checks it word for word."""

    PROSE_SPEC = Doc("spec", "Supply of widget assembly.\nThe widget shall be rated at least 100 A.\nThe enclosure shall be not more than 40 kg.")
    PROSE_SHEET = Doc("sheet", "Maker W, model W1\nThis unit is rated 120 A for continuous duty.\nThe enclosure weighs 36 kg.")
    REQ_OUT = {"requirements": [{"attribute": "widget rating", "predicate": "at least 100 A"},
                                {"attribute": "enclosure weight", "predicate": "not more than 40 kg"}]}

    def test_prose_spec_is_read_and_checked(self):
        class M(StubModel):
            def json(self, system, user, schema, max_tokens=500):
                if "requirements" in schema["properties"]:
                    return ModelReadsDocuments.REQ_OUT
                if "'widget rating'" in system:
                    return {"phrase": "rated 120 A"}
                return {"phrase": "weighs 36 kg"}
        r = check_compliance(self.PROSE_SPEC, self.PROSE_SHEET, llm=M(None))
        self.assertEqual(r["counts"]["complies"], 2)
        for f in r["findings"]:
            if f["id"].startswith("req:"):
                self.assertEqual(len(f["sources"]), 2)

    def test_invented_requirement_is_dropped_and_handoff_raised(self):
        bad = {"requirements": [self.REQ_OUT["requirements"][0], {"attribute": "colour", "predicate": "shall be blue"}]}
        r = check_compliance(self.PROSE_SPEC, self.PROSE_SHEET, llm=StubModel(bad))
        self.assertEqual(r["counts"]["complies"] + r["counts"]["deviates"] + r["counts"]["missing"], 1)
        f = next(f for f in r["findings"] if f["status"] == "rejected_model_output")
        self.assertTrue(f["handoff"]["needed"])

    def test_strict_spec_never_calls_the_model(self):
        class Never(StubModel):
            def json(self, *a, **k):
                raise AssertionError("model was called")
        spec = Doc("s", "1.1 Rated current shall be at least 100 A.\n1.2 Weight shall be not more than 40 kg.")
        sheet = Doc("d", "Rated current: 120 A\nWeight: 36 kg")
        r = check_compliance(spec, sheet, llm=Never(None))
        self.assertEqual(r["counts"]["complies"], 2)

    def test_prose_evidence_prequal(self):
        criteria = {"as_of": "2026-01-01", "criteria": [
            {"id": "emr", "key": "EMR", "label": "Safety rate", "kind": "number", "pass_max": 1.0, "fail_above": 1.5, "pick": "latest_year"}]}
        ev = Doc("e", "Vendor note\nOur safety record for 2025 shows an EMR of 0.82 across all sites.")
        class M(StubModel):
            def json(self, system, user, schema, max_tokens=500):
                return {"phrase": "EMR of 0.82"}
        r = prequalify("v", ev, criteria, llm=M(None))
        f = next(f for f in r["findings"] if f["id"].endswith("emr"))
        self.assertEqual(f["status"], "pass")
        self.assertTrue(f["sources"])

    def test_prose_history_leadtime(self):
        from tradeline.leadtime import read_history_any
        prose = ("Order log\nOrdered a widget from Apex on 2025-01-05, received 2025-03-02.\n"
                 "Ordered a widget from Beta on 2025-02-01, received 2025-03-29.\n"
                 "Ordered a widget from Apex on 2025-04-10, received 2025-06-05.\n"
                 "Ordered a widget from Beta on 2025-05-01, received 2025-06-26.\n"
                 "Ordered a widget from Apex on 2025-07-06, received 2025-08-31.")
        class M(StubModel):
            def json(self, system, user, schema, max_tokens=500):
                import re as _re
                orders = []
                for line in user.splitlines():
                    m = _re.search(r"Ordered a (\w+) from (\w+) on (\d{4}-\d{2}-\d{2}), received (\d{4}-\d{2}-\d{2})\.", line)
                    if m:
                        orders.append({"category": m[1], "vendor": m[2], "phrase": m[0]})
                return {"orders": orders}
        rows = read_history_any(prose, M(None))
        self.assertEqual(len(rows), 5)
        self.assertAlmostEqual(rows[0]["weeks"], 8.0, places=1)

    def test_prose_supplier_list(self):
        from tradeline.discovery import discover_vendors
        prose = Doc("s", "Notes from the market survey\nAcme supplies widget; recorded from the trade fair catalogue.\n"
                         "Boro supplies widget too, per the trade fair catalogue.")
        class M(StubModel):
            def json(self, system, user, schema, max_tokens=500):
                return {"rows": [{"vendor": "Acme", "category": "widget", "source": "trade fair catalogue"},
                                 {"vendor": "Boro", "category": "widget", "source": "trade fair catalogue"}]}
        r = discover_vendors(prose, "widget", llm=M(None))
        self.assertEqual(len(r["candidates"]), 2)
        self.assertTrue(all(c["source"] for c in r["candidates"]))

    def test_invented_supplier_is_dropped(self):
        from tradeline.discovery import discover_vendors
        prose = Doc("s", "Acme supplies widget; recorded from the trade fair catalogue.")
        class M(StubModel):
            def json(self, system, user, schema, max_tokens=500):
                return {"rows": [{"vendor": "Phantom Ltd", "category": "widget", "source": "trade fair catalogue"}]}
        r = discover_vendors(prose, "widget", llm=M(None))
        self.assertEqual(len(r["candidates"]), 0)
        self.assertTrue(any(f["status"] == "rejected_model_output" for f in r["findings"]))
