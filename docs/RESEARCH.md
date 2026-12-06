# What already exists, and the gap

Read on Dec 6, 2026 from each project's own page or README. "Covers" is our reading of those pages, not a test of the products. We did not run any of them. A product page can leave out features, so "missing" means not stated there.

Track 3 asks for one agent chain: vendor prequalification, spec compliance, bid leveling, lead time sanity, delivery risk, and a recommendation a person approves, with sources and confidence on every answer.

| Project | Type | Covers | Missing against Track 3 |
|---|---|---|---|
| Procore Bid Leveling Agent (https://www.procore.com/ai/agents/bid-leveling) | Product | Standardizes sub bids, compares scope and cost against specs, surfaces exclusions and price gaps | Partial. Page states no per-value source proof, no lead time check, no delivery risk. Closed, hosted |
| BidLevel by ProcurePay (https://bidlevel.ai/) | Product | Extracts scope line items, levels quotes | Partial. Leveling only, per its page |
| Boon AI (https://www.getboon.ai/bid-leveling), Folio (https://joinfolio.ai/products/bid-leveling), Bid Reasoner (https://bidreasoner.com/construction-bid-tabulation) | Products | Bid tab from quote PDFs, scope gaps | Partial. Same gap: leveling without prequal, lead time or risk in one chain |
| Procore, Highwire prequalification (https://www.highwire.com/prequalification, https://www.procore.com/prequalification) | Products | Vendor risk and safety prequalification | Partial. Prequal only, not tied to the bids |
| Procore Submittal Review, Trunk Tools, Part3, Specset, Nomic (https://www.procore.com/ai/agents/submittal-review, https://trunktools.com/tools/trunksubmittal/, https://www.specset.com/use-cases/submittal-review) | Products | Check submittals against spec sections, draft a response | Partial. Compliance only, not connected to price or award |
| Zip, Coupa, Ivalua, GEP (https://zip.com/products/sourcing, https://www.ivalua.com/blog/ai-procurement-software/) | Enterprise suites | Sourcing events, scoring, agents inside source-to-pay | Broad, not construction equipment specific on their pages. Closed and priced as suites |
| anmolsam/bidreader (https://pypi.org/project/bidreader/) | Open source library | Reads sub quotes, cites page and exact source text, checks qty x price = amount, finds exclusions, MCP | Partial. Strong on extraction proof. No prequal, spec compliance, lead time or risk |
| RLFreddy/ai-procurement-agent (https://github.com/rlfreddy/ai-procurement-agent) | Open source app | LLM reads 3 quotes, code picks the cheapest compliant buy, quotes checked against the file, a person approves each PO | Partial. Closest in spirit (guard plus approval). Cheapest-item purchasing, not equipment bids, no lead time or risk |
| PriyanshuGeTRekT/rfp-intelligence (https://github.com/PriyanshuGeTRekT/rfp-intelligence) | Open source | 20 field record per bid folder, every value cited to file, page and quote, addenda applied | Partial. Extraction and Q&A, not the award chain |
| Nour-Elrouby/rfp-vendor-evaluation-agent, CopelandBEC/openrfp (https://github.com/Nour-Elrouby/rfp-vendor-evaluation-agent, https://github.com/CopelandBEC/openrfp) | Open source | LLM scoring of proposals against RFP criteria | Partial. Scores, no leveling to a common scope, no lead time |
| zavora-ai/mcp-procurement, erimyararbas/rfq-mcp-server (https://github.com/zavora-ai/mcp-procurement, https://github.com/erimyararbas/rfq-mcp-server) | Open source MCP | Broad procurement tool surfaces, RFQ quote comparison with confirmation | Plumbing and workflow. Per their READMEs, no spec compliance or lead time forecast |
| Dipanshur19/kaya-ai ROJ Guard (https://github.com/Dipanshur19/kaya-ai) | Kaya entry, Track 2 | Material delay risk from POs, emails, schedules, XGBoost, Neo4j, human mitigation | Different track. Risk side only, no bid evaluation |
| Devpost: Procure AI (https://devpost.com/software/procure-ai-29v4ng), Procurement Wizard (https://devpost.com/software/procurementwizard), ProcurePilot (https://devpost.com/software/asfs) | Hackathon entries | Vendor search, RFQ sending, quote comparison, negotiation | Partial. Pages describe sourcing and outreach. Vendor discovery by an LLM is exactly what the Kaya brief penalizes when invented |
| Lead time data: Open Factory, Wood Mackenzie as cited by WattAnalysis (https://open-factory.com/articles/transformer-160-weeks/, https://newsletter.wattanalysis.com/the-transformer-sets-the-date/) | Market data | Published switchgear and transformer lead time ranges | Market averages, not a check of one vendor's promise against history |
| Practitioner threads: r/estimators (https://www.reddit.com/r/estimators/comments/1n9jlgk/how_do_you_handle_leveling_bids_subs/), r/procurement (https://www.reddit.com/r/procurement/comments/1kx0n6t/anyone_find_any_ai_actually_valuable_in/) | Reddit | Leveling is done by scope checklist in Excel, with phone calls for missing scope. Buyers say general chat AI helps with contracts but see little beyond it, and warn against putting proprietary data in hosted models | Shows the need: a checklist per scope, calls for gaps, and private hosting |

## Talira catalog search (Dec 6, talira.ai, five queries)

Searched bid leveling, vendor prequalification, spec compliance, lead time prediction and procurement MCP. Three returned "nothing in the catalog fits" (spec compliance, lead time, procurement MCP). Two returned one result, Northspyre (https://talira.ai/?q=bid%20leveling%20for%20construction%20subcontractor%20quotes&format=md), at fit 0.38 and 0.46: a real estate development platform that Talira lists for comparing contractor bids by past performance and for lender draw packages. Not a match for equipment bid evaluation: it covers the owner-developer side, and its listing says nothing about spec compliance, lead time or source checks. Talira says an empty result means unlisted, not nonexistent, so this adds no new competitor and does not change the gap below.

## The gap

Nothing we found chains prequal, spec compliance, leveling to a common scope, a lead time check against history, delivery risk and an approval gate in one run where every value is checked against the source. The strongest open projects do one link well (bidreader: extraction proof; RLFreddy: approval gate; rfp-intelligence: cited extraction).

## What tradeline takes from this

- Verbatim proof on every value, including anything a model returns (bidreader and rfp-intelligence show this is what buyers distrust AI for).
- A person approves, the agent never orders (RLFreddy, and the Kaya brief).
- Private by default: the core needs no model, and the optional model runs locally (the r/procurement privacy comment).
- The one chain across five checks, with the open items handed to a person.

## Ideas considered, and what was built

| Idea | From | Built? |
|---|---|---|
| Check qty x unit price and stated totals | bidreader's arithmetic check (its README) | Yes, our own rule, flagged to a person |
| Cite page and exact text for every value | bidreader, rfp-intelligence | Already built before the research (218 of 218 sources verified across both packages) |
| Code decides, the model only reads and its output is checked against the file | RLFreddy, bidreader | Already the design, now also covers the local model |
| Person approves, with a durable record | RLFreddy (immutable approval) | Yes: hash-chained decision log, CLI only, approve needs open items acknowledged |
| Scope gaps and exclusions surfaced | Procore, Boon, BidLevel pages | Already built (imputed, gap, excluded findings) |
| Phone the vendor about each gap | r/estimators threads | Yes: questions per vendor, with sources |
| Plug numbers for missing scope | r/estimators | Already built (median of other bids, marked imputed) |
| Apply addenda to the base documents | rfp-intelligence | Not built. A later step |
| Free-model friendly, runs locally | bidreader, r/procurement privacy comment | Yes (optional local model) |
| Vendor discovery | Devpost entries (LLM vendor search), Procore network | Built differently: ranks suppliers from a supplied list with a source on every row plus the user's own history, drops unsourced rows. No outreach, no web search, no invented names |
| Equivalent product search | Submittal-review products (spec vs submittal) | Built on the same compliance check: candidate datasheets supplied by a person, each marked equivalent, possible, unsourced or falls short |

## Honest limits

We did not run the competitors, and our numbers come from self-made data. Commercial tools may do more than their pages say, and they have real customers and real vendor data, which we do not.
