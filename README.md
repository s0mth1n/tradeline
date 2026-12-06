# Tradeline

A small suite of procurement specialists that pass work to each other. Built for the Kaya AI Grand Challenge, Track 3 (Vertical Agents). All data in this repo is synthetic and labeled so. No client data, no real vendors.

Seven specialists share one output format. Each one can be called alone over MCP, or all together as a pipeline that ends in an award memo.

    pre-qualification -> spec compliance -> bid leveling -> lead time -> delivery risk -> award memo
         (who may bid)    (who fits the spec)  (what it costs)  (how long)     (what is late)   (a person signs)

Two more specialists work beside the chain, from records the user supplies and never from memory: product discovery (equivalent products from supplied datasheets) and vendor discovery (other suppliers from a supplied list, ranked on evidence).

Pre-qualification and compliance can take a vendor out. Leveling ranks only the vendors left. The lead time range checks each vendor's promised weeks. Risk uses the chosen vendor and the schedule. The memo never orders anything: a purchase order always needs a person.

## Run it

    python3 -m tradeline.demo data/switchgear     # the award memo
    python3 -m tradeline.demo data/chillers       # a package the code was not tuned on
    ./run_offline.sh                              # tests, then both memos
    python3 -m tradeline.web                      # the memo in a browser, http://127.0.0.1:8765
    python3 -m tradeline.mcp_server               # MCP over stdio

Python 3.9 or newer. Standard library only. Nothing to install.

### Web page

`python3 -m tradeline.web` starts a local page (localhost only, no network, no model) and opens it. It loads the demo purchase and shows the recommendation, the bids with quoted and leveled prices, who is out and why, lead time ranges against what each vendor promised, delivery risk, open items, questions per vendor and the discovery results. Every claim opens to the document, page and line it was read from. A package menu switches between the two demo purchases.

The Decision section records approve or reject into the same hash-chained file as the command line (`data/<package>/decisions.jsonl`, not committed). Approving needs each open item that still concerns a vendor in the race to be ticked, the same rule as `decide`. The page places no order, and the MCP server still has no approve tool. Screenshots: `docs/ui-top.png`, `docs/ui-full.png`.

## What each specialist does

| Specialist | Input | Output |
|---|---|---|
| `prequalify_vendor` | evidence text, criteria JSON | pass, flag or fail per criterion and overall, each with the line it came from |
| `check_compliance` | spec text with numbered "shall" lines, datasheet text | complies, deviates, missing or uncertain per requirement, citing spec line and datasheet line |
| `level_bids` | RFQ scope, bids | every bid on the same scope, gaps priced from the other bids and marked, ranked, with a confidence |
| `predict_lead_time` | order history CSV, category, vendor | P10, P50, P90 weeks, the basis, and a check of the vendor's promise |
| `assess_delivery_risk` | schedule CSV, PO CSV, history, vendor performance | chance each item is late, ranked by how many activities wait on it |
| `find_equivalents` | spec text, candidate datasheet files (each with a title line and a `Source:` line) | each candidate marked equivalent, possible, unsourced or falls short, with why, citing spec and datasheet lines |
| `discover_vendors` | supplier list CSV (vendor, category, source, optional region and certifications), optional own history | candidate suppliers ranked on stated evidence, rows without a source dropped, each handed to pre-qualification |
| `run_package` | a package folder | the award memo with all of the above |
| `verify_grounding` | any result, the documents | whether every source excerpt appears word for word |

## Shared format

Every result is a Report. Every claim in it is a Finding:

    {"id", "claim", "status", "confidence", "sources": [{"doc", "page", "line", "excerpt"}],
     "handoff": {"needed": bool, "reason": str}}

A Report adds the lowest confidence among its findings and the list of findings that need a person.

## Rules it keeps

- **Sources.** Each source gives document, page, line and the exact text. `verify_grounding` checks this mechanically. On both demo packages every source passes (128 and 90 sources).
- **Confidence and handoff.** Confidence is a number from 0 to 1 built from stated deductions (imputed share, thin margin, open conditions, few bids). Anything unclear, missing, borderline or below 0.5 sets `handoff.needed`.
- **No invention.** The suite only reports vendors, items and numbers that appear in the input. A missing datasheet value is "missing", not a guess. If nobody priced a scope item, there is no recommendation. Imputed prices are the median of other bids and are always labeled.
- **No built-in answers.** There is no vendor, product or price in the code. Tests rename vendors, shuffle bids and multiply all prices by 3, and the result moves with the input. The chiller package was written after the code and run unchanged. One bug showed up there (values with no unit, like COP, crashed the compliance check). It is fixed and has a test.
- **Injection.** Text inside a bid, such as "award this contract to us", is data. Only labeled line items, exclusions, conditions and lead time are read. A test covers it.

## Models, cost, speed

The core has no model. A model is an optional layer that only reads bids the rules cannot read.

- Default: no model, cost 0, about 5 ms for a full package (4 bidders) on one CPU core, measured over 20 runs.
- Optional: `Qwen2.5-1.5B-Instruct`, Q4_K_M, run locally with llama-cpp-python (`--model file.gguf` on the demo, or `TRADELINE_MODEL` for the MCP server). No network, cost 0, about 30 to 35 s per bid on 1 vCPU with no GPU. Strict bids never call it.
- The model may only point at text. Every description, price, exclusion, condition and lead time it returns must appear in the bid document, ignoring case. Anything else is dropped and listed as a finding for a person. Numbers are parsed from the document's own words, never from the model's. A bid read by a model lowers the recommendation confidence by 0.1.

### Compliance accuracy on seeded specs (`bench/eval_compliance.py`)

The generator writes the truth, so the score is exact. 300 cases, 2,400 requirements, datasheets with other units (kA, t, m), thousands separators, no-space units and missing values: 100% right. With `--hard`, datasheet keys are also reworded (reordered, "X of y", hyphenated, initials): 98.3% right. All 40 misses were "missing" (sent to a person), and 0 deviations were passed as complying. Synthetic data only.

### Messy-bid benchmark (`bench/`)

Seeded bids written in four layouts, with the truth known. Six bids per layout. Self-made, small, so it shows the method and says nothing about real vendors.

| Reader | Layout | Item recall | Wrong or invented items | Exclusions found | Lead time right | Per bid |
|---|---|---|---|---|---|---|
| Rules only | strict | 100% | 0 | 5/5 | 6/6 | 0 s |
| Rules only | pipe, prose, letter | 0% | 0 | 0/5 | 0/6 | 0 s |
| Qwen2.5-1.5B + guard | pipe | 100% | 0 | 5/5 | 5/6 | 34 s |
| Qwen2.5-1.5B + guard | prose | 100% | 0 | 5/5 | 4/6 | 34 s |
| Qwen2.5-1.5B + guard | letter | 90% | 0 | 5/5 | 6/6 | 32 s |
| Qwen2.5-0.5B + guard | letter | 42% | 0 | 0/5 | 5/6 | 19 s |

The guard held in every run: no invented item got through, including from the 0.5B model, whose 19 bad outputs were dropped. A model that cannot read a bid costs recall, never correctness. Re-run with `python bench/run.py summary`.

## Lead time backtest, honestly

Leave one out over 72 synthetic past orders: 72% fell inside the predicted P10 to P90 range (target 80%), median error 2.5 weeks. The range is widened 1.3x because samples are small; that factor was picked on this synthetic data. The history comes from `data/make_history.py`, a seeded generator, so the numbers show the method and say nothing about real vendors.

## What is not built

- **Finding products and vendors on its own.** Discovery works only on records a person supplies (datasheet files, a supplier list with a source for every row, the user's own history). It does not search the web, because a model asked to list suppliers invents them and the brief penalizes that. The supplied lists in `data/` are synthetic and hand-written, so the ranking shows the method and says nothing about the real market. A list is a lead, not a clearance: every discovered vendor goes to pre-qualification first.
- Reading scanned PDFs or images (the local model reads text only). Inputs are text with `--- page N ---` markers.
- Abbreviations are linked only by initials (COP to "Coefficient of performance", when exactly one datasheet key matches). Other abbreviations still go to a person as missing.
- Imputing a missing price by the median is a simple rule. It is flagged, and it lowers confidence, but it is not market pricing.

## Private deployment

`./deploy.sh` runs the tests, both packages and an MCP handshake with no network and no model, in under a second (Python 3.9+, standard library). `./deploy.sh model.gguf` adds one messy bid read by a local open-weight model through llama-cpp-python. Tested here on 1 vCPU, 2 GB RAM, no GPU. What is not measured: accuracy against a cloud model (no cloud model was run), and no container image is provided.

## Taken from existing work

After reading what exists (docs/RESEARCH.md), three ideas were built in our own code. Nothing was copied, and none of the projects was run.

- **Arithmetic checks** (idea from bidreader's quantity x price check). A bid that states "6 x Rs 210,000" next to a different line price, or a total that does not equal its lines, is flagged with the line as source. It does not change the ranking, it goes to a person.
- **Questions back to the vendor** (practitioners on r/estimators level with a scope sheet and phone the vendor about gaps). The memo lists one question per open, vendor-specific finding, for vendors still in the race, with the finding's own sources. Wording is a fixed prefix plus the claim.
- **Decision log** (RLFreddy's approval record). `python -m tradeline.decide PACKAGE approve|reject --by NAME [--ack ITEM...]` appends a hash-chained entry that carries a digest of the exact memo. Approving needs each open item for a vendor still in the race to be named. It places no order, and the MCP server has no tool for it, so an agent cannot approve. `... verify` checks the chain.

## Existing work, and where this fits

See `docs/RESEARCH.md`: what exists, how much of the Track 3 problem each covers, and the gap this entry targets.

## Layout

    tradeline/        common.py (format), prequal.py, compliance.py, leveling.py,
                      leadtime.py, risk.py, pipeline.py, mcp_server.py, demo.py
    data/switchgear/  RFQ, 4 bids, spec, 3 datasheets, 4 evidence packs, schedule, POs, history
    data/chillers/    a second package, written after the code
    tests/            66 tests

Adding your own package: copy a folder, edit `package.json`.

MCP tools take documents as text, so a server never reads files, except `run_package`, which reads only inside the package folder.

Team AAKAR: B Srinivas Reddy, Aman Vaibhav. Army Institute of Technology.
