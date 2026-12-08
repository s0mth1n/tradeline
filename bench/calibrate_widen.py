"""Picks WIDEN, the factor that stretches the raw P10 and P90 outward when samples are few.

Method: generate a seeded synthetic history (same recipe as data/make_history.py, more categories and vendors,
several seeds), then leave-one-out backtest each candidate factor and report coverage against the 0.8 target.
The factor shipped in tradeline/leadtime.py is the smallest one that reaches the target on every seed.
Everything here is synthetic: it shows the method reaches its target on data shaped like the demo, not on real orders."""
import random
import sys
from datetime import date, timedelta

sys.path.insert(0, ".")
from tradeline.leadtime import backtest, read_history  # noqa: E402

CATS = [("switchgear", 23, 0.10, 0.30), ("transformer", 46, 0.12, 0.22), ("generator", 38, 0.14, 0.20),
        ("chiller", 28, 0.12, 0.24), ("pump", 14, 0.10, 0.28), ("panel", 10, 0.12, 0.25)]
NAMES = "Apex Borealis Cobalt Delta Everest Fjord Glacier Harbor Ironwood Juno Kodiak Lumen".split()


def gen(seed):
    rnd = random.Random(seed)
    rows = ["category,vendor,order_date,received_date"]
    for cat, base, lo, hi in CATS:
        for nv in range(rnd.randint(2, 4)):
            wk = base * rnd.uniform(0.8, 1.3)
            spread = rnd.uniform(lo, hi)
            v = NAMES[(hash((seed, cat, nv)) % len(NAMES))]
            for i in range(rnd.randint(6, 10)):
                order = date(2023, 1, 9) + timedelta(days=rnd.randint(0, 1000))
                weeks = max(4.0, rnd.gauss(wk, wk * spread))
                rows.append(f"{cat},{v} {cat.title()} Co,{order},{order + timedelta(days=round(weeks * 7))}")
    return read_history("\n".join(rows))


if __name__ == "__main__":
    demo = read_history(open("data/leadtime_history.csv").read())
    candidates = [round(1.0 + 0.05 * i, 2) for i in range(21)]
    print(f"{'widen':>6} {'demo(72 rows)':>14} " + " ".join(f"seed{s}" for s in (11, 23, 41)))
    best = None
    for w in candidates:
        covs = [backtest(demo, w)["coverage"]] + [backtest(gen(s), w)["coverage"] for s in (11, 23, 41)]
        print(f"{w:>6.2f} {covs[0]:>14.3f} " + " ".join(f"{c:>5.3f}" for c in covs[1:]))
        if best is None and all(c is not None and c >= 0.8 for c in covs):
            best = w
    print()
    print("smallest factor reaching 0.8 coverage on every set:", best)
