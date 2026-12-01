# Complete Roll Pull

`Complete Roll Pull` is a Windows-first energy-roll reporting package. One run combines:

1. front-three contract open interest for every configured energy product;
2. an AUM-ranked top-15 crude-fund methodology and known roll-volume view;
3. one fund-first holdings and roll-schedule page per enabled commodity; and
4. a detailed fund-by-fund holdings and roll appendix.

The PDF starts immediately with WTI, followed by Brent, Heating Oil, Gasoil, RBOB Gasoline, and Natural Gas. Each landscape commodity page shows every relevant ranked fund once, its latest holdings, its roll date or window and contract path, its known 30-day lots, the first three contracts and market OI, and a date-by-date `A/M` total with a summed `TOTAL KNOWN ROLL LOTS` line. Every reported lot count is rounded to the nearest whole contract. Daily allocations use largest-remainder reconciliation, so the whole-lot daily rows sum exactly to the rounded outgoing book. The Gulf Coast diesel and jet up-down products are disabled and do not appear in the PDF, email, images, or roll-pressure product rows. The full fund-by-fund official-pull appendix remains at the end. The Outlook body begins with the same WTI page and follows the same commodity order.

The current catalog contains 33 evidence-tracked vehicles, of which 21 are eligible for the U.S. commodity-focused crude-exposure ranking. The ranking uses dated official USD AUM only and is recomputed from that candidate buffer on every run. Missing or non-comparable AUM is never estimated, converted from another currency, or used to fill a rank. Active funds are not excluded: a dated direct position whose execution day is unpublished enters the expiry-bounded `U` lane when its exact contract must roll or exit inside the horizon. Dynamic paths without current direct lots remain `TBD`; index overlays and synthetic or swap-only structures remain `N/A` or explicitly unsupported. The PDF appendix retains the wider configured evidence universe, including vehicles that do not enter the top-15 numeric-lot scope.

The package preserves a strict distinction between:

- `provider_announced`: an exact schedule from an official provider file;
- `observed_holdings`: a dated official portfolio file;
- `B-DYNAMIC`: dated direct futures lots whose future roll timing and destination can only be observed from successive official holdings;
- `published_methodology_dynamic_destination`: a published calculation window whose selected outgoing and destination contracts still require current confirmation;
- `official_annual_target_weight`: a published index target, not a fund holding;
- `projected_methodology`: a date calculated from a published rule, not proof of execution;
- `observed_unscheduled_expiry_need`: a dated direct book that must roll or exit by contract expiry, with no guessed execution day;
- `benchmark_component_weight_synthetic_replication`: a current benchmark weight for a synthetic ETF or ETC, not a direct futures holding; and
- an explicit coverage gap when an official automatic source is temporarily unavailable.

Market OI is a separate measure. Each `front_three_contracts` row is Bloomberg open contracts in one exact dated market contract; it is not an estimate of how many contracts must roll. Tracked fund lots are joined by normalized product and delivery month, then reported separately as gross and signed holdings. Provider-announced schedule estimates (`A`) and published-methodology projections (`M`) remain separate from observed-unscheduled expiry needs (`U`). The all-in total is `A + M + residual U`, with already scheduled A/M lots deducted from the same fund/product/delivery-month book before U is added.

## One-click Windows run

Before the first production send, copy `config\email_recipients.example.txt` to
`config\email_recipients.txt`, replace the placeholder, and confirm the recipient list. The live recipient file is Git-ignored and must never be committed.

Then double-click the only Windows launcher, `Complete_Roll_Pull.bat`. Its menu provides configuration check, official-source demo draft, live test draft, live report without Outlook, and confirmed production send. The production option requires typing `SEND` before Outlook is invoked. For command-line use, pass `check`, `demo`, `test`, `report`, or `send` to the same BAT file.

The first click prefers 64-bit Python 3.12, then falls back to 3.11 or 3.13. It creates a managed environment, repairs `pip` if necessary, installs pinned dependencies, and runs the selected action. An existing 3.14 environment is automatically replaced with a supported version. Runtime files stay outside the project:

```text
%USERPROFILE%\pyenvs\complete-roll-pull
%LOCALAPPDATA%\CompleteRollPull
%LOCALAPPDATA%\CompleteRollPull\latest_run.txt
```

## Requirements

- 64-bit Python 3.12 preferred; Python 3.11 or 3.13 supported as fallbacks
- Bloomberg Terminal running on the same Windows machine for the front-three OI inventory
- Bloomberg Desktop API access at `localhost:8194`
- Classic Outlook desktop with an active mail profile for display/send modes
- Internet access on the first run and for public-document refreshes

The pinned runtime environment includes `pip-system-certs==5.3` so Python HTTPS
requests use the Windows certificate store.

The roll-calendar and index-weight layer uses public official sources. The front-three open-interest inventory uses Bloomberg because equivalent timely ICE/CME coverage for every configured product is not available from one unrestricted public feed.

During a live pull, the command window identifies each Bloomberg stage and prints
the exact securities in every request. Heating Oil, for example, will show lines
containing `HOU6 Comdty`, `HOV6 Comdty`, and `HOX6 Comdty` when those are the
discovered front three. Session connection is capped at 10 seconds; field requests
retain the 120-second response allowance but print a five-second waiting heartbeat.

## Report layout

The commodity pages are landscape letter pages; the holdings appendix remains portrait. The PDF is ordered as follows:

1. WTI fund holdings and roll schedule
2. Brent fund holdings and roll schedule
3. Heating Oil fund holdings and roll schedule
4. Low Sulfur Gasoil fund holdings and roll schedule
5. RBOB Gasoline fund holdings and roll schedule
6. Natural Gas fund holdings and roll schedule
7 onward. Detailed holdings and roll appendix for the wider configured evidence universe

The appendix normally places two funds on a page. A fund with more than six reported energy-derivative positions receives a full page so every reported crude, ULSD/heating-oil, gasoil, gasoline, and natural-gas line remains visible. The final page count therefore expands with the live book and configured universe.

The commodity-page scope is deliberately narrower than the appendix. It includes only eligible U.S.-listed commodity-focused funds with WTI or Brent exposure and comparable dated official USD AUM. Rank does not imply direct futures disclosure: direct books can contribute observed lots, dynamic books remain unforecast until the contract path is confirmed, index-future overlays are not allocated to commodities, and swap/synthetic vehicles do not receive inferred component lots. The eligible pool is maintained as a buffer so the next supported fund can enter automatically when relative AUM changes. See `docs\FUND_UNIVERSE_AUDIT.md` for the ranked set, candidate buffer, broader retained universe, and evidence limits.

## Automatic public roll update

Every report run automatically:

1. validates the configured fund catalog, current index weights, AUM-ranking eligibility, and source-certification fields;
2. recalculates S&P GSCI, S&P GSCI Dynamic Roll, BCOM, the Bloomberg WTI Multi-Tenor index, BCOM energy/petroleum/single-product subindexes, BCOM 3 Month Forward, Bloomberg Energy and Metals Equal-Weighted, Bloomberg Balanced WTI, and current DBIQ business-day windows;
3. uses the NYSE-defined S&P GSCI calendar and a NYMEX/London intersection for BEMEWTR, and maps deterministic designated contracts only where the published methodology supports them;
4. pulls and normalizes official USCF holdings for USO, BNO, USL, UGA, UNG, UNL, USCI, and SDCI;
5. pulls the official USCF annual roll-date CSV, including UNG/UNL announced natural-gas dates and USCI/SDCI fund-level windows when published;
6. reads official public ProShares holdings and dated AUM for UCO and SCO;
7. pulls official Invesco evidence for DBO, DBE, and DBC and requests PDBC with Cayman-subsidiary look-through enabled; PDBC's dated direct active book can enter U while its daily timing remains unpublished. It also refreshes CMOD's official factsheet, dated AUM, and swap counterparties while keeping direct and counterparty hedge lots `N/A`;
8. pulls official iShares CSVs for GSG's and CMDY's index-future overlays and COMT's direct futures book, plus dated AUM from each official product page;
9. discovers and pulls KraneShares' current dated KMLM holdings CSV, preserving signed WTI, ULSD, RBOB, and natural-gas lots and notional;
10. pulls Direxion's stable official COM holdings CSV, preserving current long/flat energy contracts, lots, notional, and reported holdings percent;
11. posts the official page-derived request to abrdn's holdings service for BCI and BCD, preserving weights, market values, lots, and AUM;
12. pulls official WisdomTree factsheets for CRUD, HEAT, UGAS, AIGE, AIGO, and BRNT and attempts product-page AUM refreshes, with dated official AUM/component fallbacks when Cloudflare blocks raw HTTP;
13. finds and parses the latest available official Amundi LYTR monthly factsheet for current BEMEWTR component weights and AUM;
14. routes HGER, FTGC, SDCI, NBCM, and GCC through their documented official page, holdings, methodology, or regulatory evidence boundaries;
15. retrieves directly accessible official public index PDFs, including the separate Bloomberg 4W wrapper methodology, and records their hashes; the Global Commodity Future Tracker, U.S.-Traded Energy 3-Day Tracker, and Equal-Weighted Sector families remain reference-only until an official fund mapping is established;
16. optionally writes Bloomberg reference fields for BEMEWTR, BCOM, BCOM 3 Month Forward, LYTR, BCI, and BCD when Desktop API entitlements are available;
17. ranks the eligible U.S. crude-exposed candidate buffer by dated official USD AUM and restricts numeric roll-pressure aggregation to the resulting top 15; and
18. writes normalized CSV/JSON evidence files, `coverage_certification.csv`, `roll_intelligence_report.json`, and `data\product_roll_pressure.json` / `.csv` under the timestamped runtime folder.

USCF's public holdings API supplies the current contract quantity and market value. The report preserves those reported values exactly, then calculates a separately labeled indicative roll-lot figure from the latest outgoing-contract quantity and the announced roll window. Daily USCF allocations use full U.S. fund business days, so Labor Day and other full business holidays receive no lots even when futures trade a shortened session. For UNL, only the expiring lead contract is mapped to the contract twelve months forward. These are estimates of the current book to be rolled, not provider order instructions or guarantees of execution.

SDCI is handled separately from USCF funds that have a row in the fetched annual provider CSV. Its published SummerHaven methodology establishes a fifth-to-last-business-day selection and four-day month-end rebalance framework, but the fetched 2026 provider CSV has no SDCI row. The report therefore preserves the methodology context while leaving daily lots unquantified until the outgoing and destination contracts are confirmed.

S&P may block generic scripted PDF requests on some networks. This does not stop the report: versioned official values remain bundled with their source URL, and source-refresh status records the fallback. Every configured vehicle has an official evidence route, although NBCM current holdings and GCC current machine-ingested holdings remain explicit unsupported gaps. PDBC's subsidiary look-through is refreshed live when available and may reuse only a dated official cache no more than seven days old. The 2026 S&P designated-contract table is not carried into 2027: supported roll dates remain visible, but unsupported future contract pairs remain blank until the next annual table is configured. GSG is correctly shown as one observed S&P GSCI Excess Return index-future overlay plus separate benchmark look-through targets; its overlay lots are never allocated across commodities. CMDY is likewise kept as one reported index-future overlay. HGER's swap/index-equivalent exposure is not converted into direct or counterparty futures lots. PDBC and FTGC dated direct positions can enter `U` when their exact exchange contracts expire inside the horizon, but no daily execution date or destination is invented. COMT's current direct lots remain visible, but its daily roll lots stay `TBD` until dated holdings confirm an effective contract change and selected destination; the contract may remain unchanged. CMOD and other synthetic vehicles show benchmark exposure and dated AUM but explicitly state that direct futures lots, counterparty hedge lots, and book values do not apply.

The public fund/index layer does not require Bloomberg. A live Bloomberg Terminal can add an entitlement-dependent reference snapshot, but a field or entitlement failure falls back to the same public-source report without blocking it. The six enabled commodity pages and exact front-three market-OI fields continue to require Bloomberg Desktop data.

If the live Invesco, KraneShares, or Direxion service is temporarily unavailable or rate-limited, the updater may reuse only a dated official snapshot from a prior local run that is no more than seven calendar days old. The manifest and warnings label that fallback as `reused_recent_official_cache`; an older or missing cache remains an explicit unavailable holding rather than being silently carried forward.

See `docs\PUBLIC_ROLL_SOURCES.md` for coverage and source boundaries.

## Optional official holdings inputs

To add a dated official fund file without changing code:

1. name the file `TICKER__YYYY-MM-DD__holdings.csv`;
2. place it in `public_roll\inputs\holdings`; and
3. double-click the normal BAT again.

For an announced schedule, use `public_roll\inputs\roll_schedules` with columns such as:

```text
fund_ticker,index_id,product,roll_date,roll_start,roll_end,from_contract,to_contract,target_roll_in_pct,status,source_url,notes
```

Raw provider files remain local and Git-ignored. Automatically downloaded evidence is stored only in the timestamped runtime folder. A manually supplied newer official file can still override a temporary source gap without changing code.

## Open-interest selection

For each exact front/deferred contract pair:

```text
Total nearby OI = front OI + deferred OI
Front share (%) = 100 * front OI / Total nearby OI
Percent complete (%) = 100 * deferred OI / Total nearby OI
```

The current front/deferred pair still drives the freshness and contract-selection quality gates. Standard futures retain validated historical pair calculations internally. The disabled Gulf Coast definitions retain their separate recent-pair logic for possible future use, but they are not pulled or rendered by the default report. The previous four-panel historical pace charts are no longer part of the PDF or email. Exact Bloomberg last-trade dates control the first-three contract identities; last-delivery dates are diagnostic only.

## Command-line use

On Windows, choose option 6 in `Complete_Roll_Pull.bat` for live public fund positioning.
The equivalent command with an explicit output directory is:

```powershell
python -m roll_tracking.cli positions --output-dir output/fund_positions
```

This writes a timestamped standalone HTML report and the underlying CSV and JSON files.
It works without Bloomberg or Outlook. The first table shows gross HO and gasoil lots by
delivery. Each of the six markets has signed fund holdings, sized roll paths with daily
allocations, and index and provider calendars. Every disclosed book is eligible for
display, and a separate rank identifies the existing top-15 crude-fund universe.
To set the report date explicitly, pass `--as-of YYYY-MM-DD`. Public endpoints usually
serve their latest disclosure, so historical coverage depends on dated inputs.

```powershell
python -m pace_of_roll.cli --email-mode display
python -m pace_of_roll.cli --email-mode send
python -m pace_of_roll.cli --demo --refresh-public-in-demo --email-mode none --output-dir output\demo
python -m pytest
```

Every successful run writes one PDF, an HTML email preview, six commodity PNGs, normalized roll/holdings CSVs, `roll_intelligence_report.json`, `data\product_roll_pressure.json`, `data\product_roll_pressure.csv`, public-source status, and `manifest.json`. It also writes `official_pull_copy\`, containing stable copies of the exact normalized official holdings pull, source-backed roll schedule, coverage certification, source manifest, and public-source refresh status used for that report. Delivery is blocked if Bloomberg data is stale, product dates diverge, any commodity or appendix page fails structural validation, a product does not have three live contract identities, the fund rows do not reconcile to product totals, a daily total does not reconcile to its A/M sum, an official-pull file is missing, an inline image is missing, or any required report asset fails validation.

### Machine-readable roll-pressure outputs

`data\product_roll_pressure.json` has a versioned envelope with `generated_at`, `as_of`, `ranking_scope`, evidence-class definitions, and one row per enabled OI product. The CSV flattens the same product rows and JSON-encodes `front_three_contracts`, `fund_roll_details`, and the U-position detail. Each `fund_roll_details` item contains the fund, latest holdings lines, roll date/window and contract path, separate `A`, `M`, and expiry-bounded `U` lots, and the reconciled 30-day total. Each `front_three_contracts` item retains rank, exact contract, delivery month, expiry, market OI, tracked ranked-fund gross/signed lots, contract-assigned `A`, `M`, residual `U`, and total known 30-day need.

`roll_data\roll_intelligence_report.json` contains the ranked fund records, the complete fund-level 30-day projections, `daily_product_roll_totals`, and the separately built month-end projection/date/total records. Each daily product record keeps `announced_lots`, `methodology_lots`, `total_lots`, and contributing funds as separate fields. Use these fields—not the market OI columns—when consuming the calculated roll-lot series programmatically.

## Safety boundaries

- Production sends directly through Classic Outlook; test and demo modes display drafts and never send.
- Once Outlook `Send()` is invoked, an ambiguous result is never retried automatically.
- Public index targets are never labeled as observed fund holdings.
- Provider-announced schedules are never inferred from a generic index rule.
- Raw Bloomberg and provider files, generated reports, logs, and environments remain outside Git.
- This package is analytics/report automation, not trading advice.
