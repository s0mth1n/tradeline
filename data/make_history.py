"""Writes the synthetic history files. Everything here is invented for the demo, from the simple process below.
The lead time and slip numbers do not describe any real company."""
import csv
import random
from datetime import date, timedelta

rnd = random.Random(7)
BASE = {  # category -> {vendor: (median weeks, spread)}
    "switchgear": {"Apex Power Systems": (23, 0.12), "Borealis Switchgear": (20, 0.10),
                   "Cobalt Electric": (21, 0.30), "Delta Gear Works": (27, 0.15)},
    "transformer": {"Meridian Transformers": (44, 0.15), "Ironwood Electric": (52, 0.20)},
    "generator": {"Northfield Power": (36, 0.14), "Apex Power Systems": (40, 0.18)},
    "chiller": {"Glacier HVAC": (26, 0.12), "Summit Cooling": (30, 0.22)},
}
rows = []
for cat, vendors in BASE.items():
    for v, (wk, spread) in vendors.items():
        for i in range(9 if cat == "switchgear" else 6):
            order = date(2023, 1, 9) + timedelta(days=rnd.randint(0, 1000))
            weeks = max(4.0, rnd.gauss(wk, wk * spread))
            rows.append((cat, v, order.isoformat(), (order + timedelta(days=round(weeks * 7))).isoformat()))
rows.sort(key=lambda r: (r[2], r[0]))
with open("leadtime_history.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["category", "vendor", "order_date", "received_date"])
    w.writerows(rows)

SLIP = {"Apex Power Systems": (3, 6), "Borealis Switchgear": (1, 4), "Cobalt Electric": (24, 14),
        "Delta Gear Works": (10, 8), "Meridian Transformers": (14, 10), "Ironwood Electric": (30, 12),
        "Northfield Power": (5, 6), "Glacier HVAC": (2, 5), "Summit Cooling": (12, 9)}
perf = []
for v, (mu, sd) in SLIP.items():
    for i in range(8):
        promised = date(2024, 1, 15) + timedelta(days=rnd.randint(0, 800))
        perf.append((v, f"{v.split()[0][:3].upper()}-{i + 1:02d}", promised.isoformat(),
                     (promised + timedelta(days=round(rnd.gauss(mu, sd)))).isoformat()))
with open("vendor_performance.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["vendor", "po", "promised_date", "actual_date"])
    w.writerows(perf)
