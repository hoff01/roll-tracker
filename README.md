# Complete Roll Pull

`Complete Roll Pull` is a Windows-first energy-roll reporting package. One run combines:

1. a public index/fund roll calendar and holdings-status summary;
2. the existing seven-product Bloomberg open-interest migration report; and
3. a detailed fund-by-fund holdings and roll appendix.

The PDF and Outlook email begin with a matrix covering **today plus the next five trading days** for WTI, Brent, NY Harbor ULSD/heating oil, gasoil, RBOB gasoline, and natural gas, followed by every configured roll window that intersects the next 31 calendar days. The matrix calculates indicative outgoing lots only when a dated official direct book can be matched to a confirmed outgoing contract and an effective roll. Dynamic-selection windows remain `TBD`; index overlays and synthetic vehicles remain `N/A`. The PDF ends with all 26 configured passive or rules-based/index-linked oil, petroleum, energy, natural-gas, and broad-commodity vehicles, their holdings or benchmark mix, current contract, reported or explicitly calculated weight, book value/notional, quantity, next roll window, source, AUM when published, and evidence certification.

The package preserves a strict distinction between:

- `provider_announced`: an exact schedule from an official provider file;
- `observed_holdings`: a dated official portfolio file;
- `B-DYNAMIC`: dated direct futures lots whose future roll timing and destination can only be observed from successive official holdings;
- `official_annual_target_weight`: a published index target, not a fund holding;
- `projected_methodology`: a date calculated from a published rule, not proof of execution; and
- `benchmark_component_weight_synthetic_replication`: a current benchmark weight for a synthetic ETF or ETC, not a direct futures holding; and
- an explicit coverage gap when an official automatic source is temporarily unavailable.

## One-click Windows run

Before the first production send, confirm the recipient list in `config\email_recipients.txt`.

Then double-click:

- `Run_Complete_Roll_Pull.bat` - pulls current report data, builds and validates the PDF/email, and sends through Classic Outlook.
- `Test_Complete_Roll_Pull.bat` - uses real data but opens an Outlook draft instead of sending.
- `Demo_Complete_Roll_Pull.bat` - uses deterministic synthetic open-interest data and opens a draft.
- `Check_Complete_Roll_Pull.bat` - validates configuration without Bloomberg or Outlook.

The first click finds Python 3.11-3.14, creates a managed environment, repairs `pip` if necessary, installs pinned dependencies, and runs the report. Runtime files stay outside the project:

```text
%USERPROFILE%\pyenvs\complete-roll-pull
%LOCALAPPDATA%\CompleteRollPull
%LOCALAPPDATA%\CompleteRollPull\latest_run.txt
```

## Requirements

- 64-bit Python 3.11, 3.12, 3.13, or 3.14
- Bloomberg Terminal running on the same Windows machine for the existing OI pages
- Bloomberg Desktop API access at `localhost:8194`
- Classic Outlook desktop with an active mail profile for display/send modes
- Internet access on the first run and for public-document refreshes

The new roll-calendar and index-weight layer uses public official sources. The existing open-interest charts still use Bloomberg because equivalent timely ICE/CME coverage for every configured product is not available from one unrestricted public feed.

## Report layout

The offline deterministic reference report contains 21 portrait letter pages:

1. Today-plus-next-five-trading-day projected-lot matrix plus next-31-day roll summary
2. Heating Oil pace of roll
3. Low Sulfur Gasoil pace of roll
4. Brent pace of roll
5. Gulf Coast Up-Down pace of roll
6. Gulf Coast Jet Up-Down pace of roll
7. RBOB Gasoline pace of roll
8. WTI pace of roll
9-21. Detailed holdings and roll appendix for 26 vehicles

Connected runs add full-page appendix cards when a fund has more than six reported energy-derivative positions. This keeps every reported crude, ULSD/heating-oil, gasoil, gasoline, and natural-gas line visible, so the final page count can expand with the live book.

The configured vehicle universe is USO, BNO, USL, UGA, UNG, UNL, UCO, SCO, DBO, DBE, DBC, GSG, BCI, BCD, USCI, COMT, KMLM, COM, CMDY, CRUD, HEAT, UGAS, AIGE, AIGO, BRNT, and LYTR. KMLM and COM publish direct lots but select roll timing dynamically, so the report observes current signed/long-flat books without manufacturing future dates. CMDY discloses one Bloomberg Roll Select index-future overlay rather than direct component lots. CRUD, HEAT, UGAS, AIGE, AIGO, BRNT, and LYTR use synthetic replication, so benchmark exposure is shown but direct vehicle/counterparty futures lots are not inferred. Discretionary active strategies are intentionally excluded; see `docs\FUND_UNIVERSE_AUDIT.md` for the retained, excluded, inactive, and watchlist audit.

## Automatic public roll update

Every report run automatically:

1. validates the 26-vehicle passive/rules-based index-linked catalog, current index weights, and source-certification fields;
2. recalculates S&P GSCI, S&P GSCI Dynamic Roll, BCOM, the Bloomberg WTI Multi-Tenor index, BCOM energy/petroleum/single-product subindexes, BCOM 3 Month Forward, Bloomberg Energy and Metals Equal-Weighted, Bloomberg Balanced WTI, and current DBIQ business-day windows;
3. uses the NYSE-defined S&P GSCI calendar and a NYMEX/London intersection for BEMEWTR, and maps deterministic designated contracts only where the published methodology supports them;
4. pulls and normalizes official USCF holdings for USO, BNO, USL, UGA, UNG, UNL, and USCI;
5. pulls the official USCF annual roll-date CSV, including UNG/UNL announced natural-gas dates and USCI's fund-level window;
6. reads official public ProShares holdings for UCO and SCO;
7. pulls official Invesco futures books for DBO, DBE, and DBC;
8. pulls official iShares CSVs for GSG's and CMDY's index-future overlays and COMT's direct futures book, plus dated AUM from each official product page;
9. discovers and pulls KraneShares' current dated KMLM holdings CSV, preserving signed WTI, ULSD, RBOB, and natural-gas lots and notional;
10. pulls Direxion's stable official COM holdings CSV, preserving current long/flat energy contracts, lots, notional, and reported holdings percent;
11. posts the official page-derived request to abrdn's holdings service for BCI and BCD, preserving weights, market values, lots, and AUM;
12. pulls official WisdomTree factsheets for CRUD, HEAT, UGAS, AIGE, AIGO, and BRNT and attempts product-page AUM refreshes, with dated official AUM/component fallbacks when Cloudflare blocks raw HTTP;
13. finds and parses the latest available official Amundi LYTR monthly factsheet for current BEMEWTR component weights and AUM;
14. retrieves directly accessible official public index PDFs, including the separate Bloomberg 4W wrapper methodology, and records their hashes;
15. optionally writes Bloomberg reference fields for BEMEWTR, BCOM, BCOM 3 Month Forward, LYTR, BCI, and BCD when Desktop API entitlements are available; and
16. writes normalized CSV/JSON evidence files plus `coverage_certification.csv` under the timestamped runtime folder.

USCF's public holdings API supplies the current contract quantity and market value. The report preserves those reported values exactly, then calculates a separately labeled indicative roll-lot figure from the latest outgoing-contract quantity and the announced roll window. For UNL, only the expiring lead contract is mapped to the contract twelve months forward. These are estimates of the current book to be rolled, not provider order instructions or guarantees of execution.

S&P may block generic scripted PDF requests on some networks. This does not stop the report: versioned official values remain bundled with their source URL, and source-refresh status records the fallback. Every configured vehicle has an automatic official source. The 2026 S&P designated-contract table is not carried into 2027: supported roll dates remain visible, but unsupported future contract pairs remain blank until the next annual table is configured. GSG is correctly shown as one observed S&P GSCI Excess Return index-future overlay plus separate benchmark look-through targets; its overlay lots are never allocated across commodities. CMDY is likewise kept as one reported index-future overlay. COMT's current direct lots remain visible, but its daily roll lots stay `TBD` until dated holdings confirm an effective contract change and selected destination; the contract may remain unchanged. Synthetic vehicles show benchmark exposure and dated AUM but explicitly state that direct futures lots and book values do not apply.

The public fund/index layer does not require Bloomberg. A live Bloomberg Terminal can add an entitlement-dependent reference snapshot, but a field or entitlement failure falls back to the same public-source report without blocking it. The seven open-interest migration pages continue to require Bloomberg Desktop data.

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

## Existing open-interest methodology

For each exact front/deferred contract pair:

```text
Total nearby OI = front OI + deferred OI
Front share (%) = 100 * front OI / Total nearby OI
Percent complete (%) = 100 * deferred OI / Total nearby OI
```

Standard futures use up to eight prior completed instances of the same delivery-month pair. The two Gulf Coast swap products use their six most recent completed monthly front/second-month rolls because historical swap OI is thin. Exact Bloomberg last-trade dates control alignment; last-delivery dates are diagnostic only.

## Command-line use

```powershell
python -m pace_of_roll.cli --email-mode display
python -m pace_of_roll.cli --email-mode send
python -m pace_of_roll.cli --demo --refresh-public-in-demo --email-mode none --output-dir output\demo
python -m pytest
```

Every successful run writes one PDF, an HTML email preview, product PNGs, normalized roll/holdings CSVs, public-source status, and `manifest.json`. Delivery is blocked if Bloomberg data is stale, product dates diverge, the PDF structure is wrong, an inline image is missing, or any required report asset fails validation.

## Safety boundaries

- Production sends directly through Classic Outlook; test and demo modes display drafts and never send.
- Once Outlook `Send()` is invoked, an ambiguous result is never retried automatically.
- Public index targets are never labeled as observed fund holdings.
- Provider-announced schedules are never inferred from a generic index rule.
- Raw Bloomberg and provider files, generated reports, logs, and environments remain outside Git.
- This package is analytics/report automation, not trading advice.
