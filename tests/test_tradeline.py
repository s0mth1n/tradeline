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
