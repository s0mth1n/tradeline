"""Compliance and product discovery on the real public documents in data/public_11kv_panel.
Prints both reports. No model needed: the transcribed files use the strict layouts."""
import json
import os
import sys

sys.path.insert(0, ".")
from tradeline.common import Doc  # noqa: E402
from tradeline.compliance import check_compliance  # noqa: E402
from tradeline.discovery import find_equivalents  # noqa: E402
from tradeline.pipeline import verify_grounding  # noqa: E402

BASE = os.path.join("data", "public_11kv_panel")

if __name__ == "__main__":
    spec = Doc("spec.txt", open(os.path.join(BASE, "spec.txt")).read())
    cat = {}
    for f in sorted(os.listdir(os.path.join(BASE, "catalog"))):
        cat[f] = Doc(f, open(os.path.join(BASE, "catalog", f)).read())
    comp = check_compliance(spec, cat["abb_unisafe_12kv.txt"], "ABB UniSafe 2.0")
    equiv = find_equivalents(spec, cat)
    docs = {"spec.txt": spec, **cat}
    for name, rep in (("compliance", comp), ("product_discovery", equiv)):
        rep["synthetic_data"] = False
        g = verify_grounding(rep, docs)
        print(f"== {name}: {rep['summary']}")
        for f in rep["findings"]:
            print(f"  [{f['status']}] {f['claim']}")
        print(f"  grounding: {g['sources_checked']} sources checked, {len(g['failures'])} failures")
        print()
    json.dump({"compliance": comp, "product_discovery": equiv}, open("/tmp/public_data_result.json", "w"), indent=1)
