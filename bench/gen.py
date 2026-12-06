"""Self-made messy bids with known answers. Seeded, so the same numbers come out every time.
Four layouts: strict (what the rules read), pipe table, prose lines, and a letter with several prices per sentence."""
import random

SCOPE = [  # (scope text in the RFQ, wording variants a vendor might use)
    ("Water-cooled centrifugal chiller 1200 kW cooling, quantity 2", ["Water-cooled centrifugal chiller 1200 kW cooling, quantity 2", "Water-cooled centrifugal chiller 1200 kW cooling, qty 2"]),
    ("Chilled water pumps, quantity 4", ["Chilled water pumps, quantity 4", "Chilled water pumps (4 nos)"]),
    ("Cooling tower fan assemblies", ["Cooling tower fan assemblies", "Cooling tower fan assemblies"]),
    ("Witness performance test at factory", ["Witness performance test at factory", "Factory witness performance test"]),
    ("Delivery to site", ["Delivery to site", "Delivery to site"]),
    ("Start-up and commissioning", ["Start-up and commissioning", "Start-up and commissioning"]),
]
BASE = [14.5e6, 1.9e6, 1.25e6, 160e3, 420e3, 380e3]
VENDORS = ["Arctic Mechanical", "Brisa Cooling", "Corvid HVAC", "Dunmore Thermal", "Eskimo Works", "Fjord Systems"]


def fmt_price(rnd, v, style):
    if style == "rs":
        return f"Rs {v:,.0f}"
    if style == "inr":
        return f"INR {v:,.0f}"
    if style == "m" and v >= 1e6:
        return f"Rs. {v / 1e6:.2f}M"
    if style == "lakh" and v >= 1e5:
        return f"Rs {v / 1e5:.1f} lakh"
    return f"{v:,.0f} INR"


def make(seed, layout):
    rnd = random.Random(seed)
    vendor = VENDORS[seed % len(VENDORS)]
    keep = [i for i in range(6) if rnd.random() > 0.35 or i < 3]
    excl = [i for i in range(6) if i not in keep and i >= 3]
    price = {i: round(BASE[i] * rnd.uniform(0.9, 1.15), -3) for i in keep}
    weeks = rnd.choice([18, 22, 24, 26, 30])
    styles = ["rs", "inr", "m", "lakh", "after"] if layout != "strict" else ["rs"]
    ps = {i: fmt_price(rnd, price[i], rnd.choice(styles)) for i in keep}
    # parsed value of a style may be rounded (M, lakh); the truth is what the document says
    truth = {}
    for i in keep:
        t = ps[i]
        from tradeline.common import money
        truth[i] = money(t)[1]
    name = lambda i: SCOPE[i][1][rnd.randint(0, 1)] if layout != "strict" else SCOPE[i][1][0]
    L = []
    if layout == "strict":
        L += [f"Bidder: {vendor}", "Date: 2026-11-22", "", "--- page 1 ---", "Line items:"]
        for n, i in enumerate(keep, 1):
            L.append(f"{n}. {name(i)} ........ {ps[i]}")
        L += ["", "--- page 2 ---"]
        if excl:
            L += ["Exclusions:"] + [f"- {SCOPE[i][0]}" for i in excl]
        L += ["Conditions:", "- Prices valid 45 days", f"Lead time: {weeks} weeks"]
        lead = weeks
    elif layout == "pipe":
        L += [f"QUOTATION | {vendor}", "Date | 22 Nov 2026", "", "Description | Qty | Price"]
        for i in keep:
            L.append(f"{name(i)} | 1 | {ps[i]}")
        L += [""] + ([f"Not included: {SCOPE[i][0].lower()}" for i in excl])
        L += ["Prices valid for 45 days from the date above.", f"Delivery period: {weeks} weeks from order."]
        lead = weeks
    elif layout == "prose":
        L += [f"{vendor} - offer for package CH-07", "We quote as follows."]
        for i in keep:
            L.append(rnd.choice([f"{name(i)} - {ps[i]}", f"{name(i)}: {ps[i]}"]))
        for i in excl:
            L.append(f"Please note {SCOPE[i][0].lower()} is excluded from our offer.")
        L += ["This offer is valid for 45 days.", f"We can deliver in about {weeks} wks."]
        lead = weeks
    else:  # letter
        L += [f"Dear Sir,", f"Thank you for the enquiry. {vendor} is pleased to offer the following for CH-07."]
        k = list(keep)
        while k:
            take = k[:2]; k = k[2:]
            L.append("; ".join(f"{name(i).lower() if j else name(i)} {ps[i]}" for j, i in enumerate(take)) + ".")
        if excl:
            L.append("We exclude " + " and ".join(SCOPE[i][0].lower() for i in excl) + ".")
        L += ["Prices are valid 45 days.", f"Delivery in {weeks} weeks from order.", "Regards"]
        lead = weeks
    return {"vendor": vendor, "text": "\n".join(L) + "\n", "truth_prices": truth, "truth_excluded": excl, "truth_weeks": lead}


def rfq_text():
    return "RFQ CH-07\n\n--- page 1 ---\nScope items:\n" + "\n".join(f"S{i + 1}. {t}" for i, (t, _) in enumerate(SCOPE)) + "\n"
