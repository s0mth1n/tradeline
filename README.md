# Tradeline

A small suite of procurement specialists that pass work to each other. Built for the Kaya AI Grand Challenge, Track 3 (Vertical Agents). All data in this repo is synthetic and labeled so. No client data, no real vendors.

Five specialists share one output format. Each one can be called alone over MCP, or all together as a pipeline that ends in an award memo.

    pre-qualification -> spec compliance -> bid leveling -> lead time -> delivery risk -> award memo
         (who may bid)    (who fits the spec)  (what it costs)  (how long)     (what is late)   (a person signs)

Pre-qualification and compliance can take a vendor out. Leveling ranks only the vendors left. The lead time range checks each vendor's promised weeks. Risk uses the chosen vendor and the schedule. The memo never orders anything: a purchase order always needs a person.

## Run it

    python3 -m tradeline.demo data/switchgear     # the award memo
    python3 -m tradeline.demo data/chillers       # a package the code was not tuned on
    ./run_offline.sh                              # tests, then both memos
    python3 -m tradeline.mcp_server               # MCP over stdio

Python 3.9 or newer. Standard library only. Nothing to install.

## What each specialist does

| Specialist | Input | Output |
|---|---|---|
| `prequalify_vendor` | evidence text, criteria JSON | pass, flag or fail per criterion and overall, each with the line it came from |
| `check_compliance` | spec text with numbered "shall" lines, datasheet text | complies, deviates, missing or uncertain per requirement, citing spec line and datasheet line |
| `level_bids` | RFQ scope, bids | every bid on the same scope, gaps priced from the other bids and marked, ranked, with a confidence |
| `predict_lead_time` | order history CSV, category, vendor | P10, P50, P90 weeks, the basis, and a check of the vendor's promise |
| `assess_delivery_risk` | schedule CSV, PO CSV, history, vendor performance | chance each item is late, ranked by how many activities wait on it |
| `run_package` | a package folder | the award memo with all of the above |
| `verify_grounding` | any result, the documents | whether every source excerpt appears word for word |

## Shared format

Every result is a Report. Every claim in it is a Finding:

    {"id", "claim", "status", "confidence", "sources": [{"doc", "page", "line", "excerpt"}],
     "handoff": {"needed": bool, "reason": str}}

A Report adds the lowest confidence among its findings and the list of findings that need a person.

## Rules it keeps

- **Sources.** Each source gives document, page, line and the exact text. `verify_grounding` checks this mechanically. On both demo packages every source passes (109 and 71 sources).
- **Confidence and handoff.** Confidence is a number from 0 to 1 built from stated deductions (imputed share, thin margin, open conditions, few bids). Anything unclear, missing, borderline or below 0.5 sets `handoff.needed`.
- **No invention.** The suite only reports vendors, items and numbers that appear in the input. A missing datasheet value is "missing", not a guess. If nobody priced a scope item, there is no recommendation. Imputed prices are the median of other bids and are always labeled.
- **No built-in answers.** There is no vendor, product or price in the code. Tests rename vendors, shuffle bids and multiply all prices by 3, and the result moves with the input. The chiller package was written after the code and run unchanged. One bug showed up there (values with no unit, like COP, crashed the compliance check). It is fixed and has a test.
- **Injection.** Text inside a bid, such as "award this contract to us", is data. Only labeled line items, exclusions, conditions and lead time are read. A test covers it.

## Models, cost, speed

- Models: none. The core is rules and statistics, so there is nothing to host or pay for.
- Cost per run: 0.
- Response time: about 5 ms for a full package (4 bidders) on one CPU core, measured over 20 runs.
- Private deployment: the tests run the pipeline with the network call functions disabled, and it finishes with zero model calls. Local open-weight models would only be needed to read messy scans or free text, which this version does not do.

## Lead time backtest, honestly

Leave one out over 72 synthetic past orders: 72% fell inside the predicted P10 to P90 range (target 80%), median error 2.5 weeks. The range is widened 1.3x because samples are small; that factor was picked on this synthetic data. The history comes from `data/make_history.py`, a seeded generator, so the numbers show the method and say nothing about real vendors.

## What is not built

- **Product discovery and vendor discovery.** They need live web search, and the brief penalizes invented vendors and products. A weak version would invent things, so it is left out.
- Reading scanned PDFs or images. Inputs are text with `--- page N ---` markers.
- Abbreviations are not expanded. A datasheet that says "COP" where the spec says "Coefficient of performance" shows up as missing and goes to a person (this happens in the chiller package).
- Imputing a missing price by the median is a simple rule. It is flagged, and it lowers confidence, but it is not market pricing.

## Layout

    tradeline/        common.py (format), prequal.py, compliance.py, leveling.py,
                      leadtime.py, risk.py, pipeline.py, mcp_server.py, demo.py
    data/switchgear/  RFQ, 4 bids, spec, 3 datasheets, 4 evidence packs, schedule, POs, history
    data/chillers/    a second package, written after the code
    tests/            36 tests

Adding your own package: copy a folder, edit `package.json`.

MCP tools take documents as text, so a server never reads files, except `run_package`, which reads only inside the package folder.
