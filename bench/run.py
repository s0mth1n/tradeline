"""python bench/run.py [model.gguf] [per-layout count]
Reads self-made bids in four layouts with the rules alone, then with a local model behind the same guard.
Prints item recall, wrong prices, invented items, exclusion recall, lead time, and seconds per bid."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gen import SCOPE, make, rfq_text  # noqa: E402
from tradeline.common import Doc  # noqa: E402
from tradeline.leveling import match_scope, parse_any, parse_rfq, excluded  # noqa: E402

LAYOUTS = ["strict", "pipe", "prose", "letter"]


def score(bid, g, scope):
    m = match_scope(scope, bid)
    right = wrong = 0
    got = {}
    for i, s in enumerate(scope):
        it, _ = m[s["id"]]
        if it is not None and excluded(s, bid) is None:
            got[i] = it["price"]
    for i, v in got.items():
        if i in g["truth_prices"] and abs(g["truth_prices"][i] - v) < 1:
            right += 1
        else:
            wrong += 1
    ex_found = sum(1 for i in g["truth_excluded"] if excluded(scope[i], bid) is not None)
    return dict(right=right, wrong=wrong, truth=len(g["truth_prices"]), ex_found=ex_found, ex_truth=len(g["truth_excluded"]),
                lead_ok=bid["lead_weeks"] is not None and abs(bid["lead_weeks"] - g["truth_weeks"]) < 0.01, rejected=len(bid["rejected"]))


def main():
    """python bench/run.py MODEL|none LAYOUT START COUNT  appends one line per bid to bench/raw_<model>.jsonl
    python bench/run.py summary                          prints the table"""
    if sys.argv[1] == "summary":
        return summary()
    model = sys.argv[1] if sys.argv[1] != "none" else None
    lay, start, count = sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    llm = None
    if model:
        from tradeline.llm import LocalLLM
        llm = LocalLLM(model)
    scope = parse_rfq(Doc("rfq", rfq_text()))
    tag = os.path.basename(model) if model else "rules"
    for k in range(start, start + count):
        g = make(100 + k, lay)
        t = time.time()
        b = parse_any(Doc("bid", g["text"]), scope, llm)
        secs = time.time() - t
        sc = score(b, g, scope)
        row = dict(model=tag, layout=lay, seed=100 + k, secs=round(secs, 2), via=b["via"][:5], **sc)
        open(f"bench/raw_{tag}.jsonl", "a").write(json.dumps(row) + "\n")
        print(json.dumps(row), flush=True)


def summary():
    import glob
    for f in sorted(glob.glob("bench/raw_*.jsonl")):
        rows = [json.loads(l) for l in open(f)]
        print(f)
        for lay in LAYOUTS:
            r = [x for x in rows if x["layout"] == lay]
            if not r:
                continue
            t = lambda k: sum(x[k] for x in r)
            print(f"  {lay:7} bids {len(r):2}  item recall {t('right') / t('truth'):.0%}  wrong or invented {t('wrong')}  "
                  f"exclusions {t('ex_found')}/{t('ex_truth')}  lead time {sum(x['lead_ok'] for x in r)}/{len(r)}  "
                  f"dropped model outputs {t('rejected')}  {t('secs') / len(r):.1f} s per bid")


if __name__ == "__main__":
    main()
