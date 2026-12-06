"""Accuracy check for the compliance specialist on seeded, unseen specs. The truth is known because the generator writes it.
Each case has 8 requirements. The datasheet uses another wording style, other units (kA for A, t for kg), thousands
separators, units with no space, and leaves some values out. Run: python bench/eval_compliance.py [cases] [--hard]. --hard also rewords the datasheet keys (reordered, 'X of y', hyphenated, initials)."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tradeline.common import Doc  # noqa: E402
from tradeline.compliance import check_compliance  # noqa: E402

ATTRS = [("Rated continuous current", "A", 100, 6000), ("Short-circuit current rating", "kA", 10, 100), ("Rated voltage", "V", 100, 700),
         ("Cooling capacity", "kW", 100, 3000), ("Shipping mass", "kg", 500, 20000), ("Sound level", "dBA", 50, 95),
         ("Operating temperature", "C", 20, 60), ("Pump flow rate", "Hz", 40, 60), ("Panel width", "mm", 400, 2400),
         ("Efficiency", "%", 80, 99), ("Apparent power", "kVA", 100, 5000), ("Motor power", "kW", 5, 500)]
OPS = [(">=", "not less than"), (">=", "at least"), ("<=", "at most"), ("<=", "not exceed"), ("==", "exactly")]
ALT = {"A": [("kA", 0.001)], "kg": [("t", 0.001)], "mm": [("m", 0.001)]}


HARD = "--hard" in sys.argv


def one(rng):
    chosen = rng.sample(ATTRS, 8)
    spec, sheet, truth = [], [], {}
    for i, (name, unit, lo, hi) in enumerate(chosen, 1):
        op, word = rng.choice(OPS)
        want = rng.randint(lo, hi)
        spec.append(f"2.{i} {name} shall be {word} {want} {unit}.")
        kind = rng.choice(["ok", "ok", "ok", "bad", "bad", "missing"])
        if kind == "missing":
            truth[f"2.{i}"] = "missing"
            continue
        d = rng.randint(1, max(2, want // 10))
        good = {">=": want + rng.choice([0, d]), "<=": want - rng.choice([0, d]), "==": want}[op]
        bad = {">=": want - d, "<=": want + d, "==": want + d}[op]
        val = good if kind == "ok" else bad
        truth[f"2.{i}"] = "complies" if kind == "ok" else "deviates"
        shown, u = val, unit
        if unit in ALT and rng.random() < 0.4:
            u, k = rng.choice(ALT[unit])
            shown = round(val * k, 4)
            shown = int(shown) if float(shown).is_integer() else shown
            if u != unit and not (shown * (1 / k) == val or abs(shown / k - val) < 1e-6):
                u, shown = unit, val
        txt = f"{shown:,}" if isinstance(shown, int) and shown >= 1000 and rng.random() < 0.5 else str(shown)
        sep = rng.choice([" ", " ", ""])
        key = name
        if HARD:
            w = name.split()
            style = rng.choice(["same", "reorder", "of", "hyphen", "initials"])
            if style == "reorder" and len(w) > 1:
                key = " ".join(reversed(w))
            elif style == "of" and len(w) > 1:
                key = f"{w[-1]} of {' '.join(w[:-1]).lower()}"
            elif style == "hyphen":
                key = name.replace(" ", "-")
            elif style == "initials" and len(w) >= 3:
                key = "".join(x[0] for x in w).upper()
        sheet.append(f"{key}: {txt}{sep}{u}")
    return "\n".join(spec), "\n".join(sheet), truth


def main(n=100):
    rng = random.Random(7)
    conf = {}
    wrong = []
    for c in range(n):
        spec, sheet, truth = one(rng)
        r = check_compliance(Doc("spec", spec), Doc("sheet", sheet), "v")
        got = {f["id"].split(":")[-1]: f["status"] for f in r["findings"] if f["id"].startswith("req:")}
        for k, t in truth.items():
            g = got.get(k)
            conf[(t, g)] = conf.get((t, g), 0) + 1
            if t != g:
                wrong.append((c, k, t, g))
    total = sum(conf.values())
    right = sum(v for (t, g), v in conf.items() if t == g)
    print(f"{n} cases, {total} requirements, {right} right ({right / total:.1%})")
    for (t, g), v in sorted(conf.items()):
        print(f"  truth {t:9} got {g or 'none':9} {v}")
    wc = sum(v for (t, g), v in conf.items() if t == "deviates" and g == "complies")
    print(f"  deviations passed as complying (the costly error): {wc}")
    return wrong


if __name__ == "__main__":
    nums = [a for a in sys.argv[1:] if a.isdigit()]
    w = main(int(nums[0]) if nums else 100)
    for x in w[:8]:
        print("  e.g.", x)
