import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from tradeline import web


class WebPage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        shutil.copytree(os.path.join(web.ROOT, "data", "switchgear"), os.path.join(self.tmp, "switchgear"))
        self.old = web.DATA
        web.DATA = self.tmp
        self.srv = web.make_server(0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        web.DATA = self.old
        shutil.rmtree(self.tmp)

    def post(self, body):
        req = urllib.request.Request(self.base + "/api/decide", json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_page_and_memo_load(self):
        self.assertIn(b"Tradeline", urllib.request.urlopen(self.base + "/").read())
        v = json.load(urllib.request.urlopen(self.base + "/api/memo?package=switchgear"))
        self.assertEqual(v["memo"]["recommended"], "Apex Power Systems")
        self.assertTrue(v["log_check"]["intact"])

    def test_open_items_follow_the_cli_rule(self):
        v = web.view("switchgear")
        ack = {o["id"] for o in v["open_items"] if o["needs_ack"]}
        self.assertNotIn("memo:approval", ack)
        self.assertFalse(any("Cobalt" in i or "Delta" in i for i in ack))
        self.assertTrue(ack)

    def test_approve_needs_names_and_acks_then_logs_to_the_cli_file(self):
        code, out = self.post({"package": "switchgear", "decision": "approve", "by": "A Person", "ack": []})
        self.assertEqual(code, 400)
        self.assertIn("acknowledged", out["error"])
        ack = [o["id"] for o in web.view("switchgear")["open_items"] if o["needs_ack"]]
        self.assertEqual(self.post({"package": "switchgear", "decision": "approve", "by": "", "ack": ack})[0], 400)
        code, out = self.post({"package": "switchgear", "decision": "approve", "by": "A Person", "ack": ack})
        self.assertEqual(code, 200)
        self.assertFalse(out["entry"]["places_order"])
        from tradeline import decide
        self.assertEqual(decide.verify_log(os.path.join(self.tmp, "switchgear", "decisions.jsonl"))["entries"], 1)

    def test_unknown_package_and_path_tricks_are_refused(self):
        for p in ("../tests", "nope", "/etc"):
            with self.assertRaises(ValueError):
                web.package_path(p)
        self.assertEqual(self.post({"package": "../x", "decision": "reject", "by": "x"})[0], 400)


if __name__ == "__main__":
    unittest.main()
