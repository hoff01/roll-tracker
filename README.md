# Complete Roll Pull

`Complete Roll Pull` is a Windows-first energy-roll reporting package. One run combines:

1. a public index/fund roll calendar and holdings-status summary;
2. the existing seven-product Bloomberg open-interest migration report; and
3. a detailed fund-by-fund holdings and roll appendix.

The PDF begins with every configured roll window that intersects the next 31 calendar days. The Outlook email places the same table above the product charts. For official USCF schedules, the table also maps the outgoing/incoming contract path from the latest book and shows indicative outgoing lots. The PDF ends with all 14 configured oil, petroleum, energy, and broad-commodity vehicles, their available holdings mix, current contract, exact reported book value and quantity, next roll window, source, and evidence status.

The package preserves a strict distinction between:

- `provider_announced`: an exact schedule from an official provider file;
- `observed_holdings`: a dated official portfolio file;
- `official_annual_target_weight`: a published index target, not a fund holding;
- `projected_methodology`: a date calculated from a published rule, not proof of execution; and
- an explicit coverage gap when unrestricted automatic data is unavailable.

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

The offline deterministic reference report contains 15 portrait letter pages:

1. Next-31-day roll summary
2. Heating Oil pace of roll
3. Low Sulfur Gasoil pace of roll
4. Brent pace of roll
5. Gulf Coast Up-Down pace of roll
6. Gulf Coast Jet Up-Down pace of roll
7. RBOB Gasoline pace of roll
8. WTI pace of roll
9-15. Detailed holdings and roll appendix for 14 vehicles

Connected runs add full-page appendix cards when a fund has more than six reported derivative positions. This keeps every holding visible; the current public sample is 16 pages because USL and UCO require dense cards.

The configured fund universe is USO, BNO, USL, UGA, OILK, UCO, SCO, DBO, DBE, DBC, PDBC, GSG, BCI, and USE.

## Automatic public roll update

Every report run automatically:

1. validates the 14-fund catalog and current annual index weights;
2. recalculates S&P GSCI, BCOM, and Bloomberg Balanced WTI business-day windows;
3. maps current public S&P GSCI and BCOM designated energy contracts;
4. pulls and normalizes official USCF holdings for USO, BNO, USL, UGA, and USE;
5. pulls the official USCF annual roll-date CSV for USO, BNO, USL, and UGA;
6. reads the official public ProShares holdings tables for OILK, UCO, and SCO;
7. retrieves directly accessible official public index PDFs and records their hashes;
8. falls back to the bundled, source-linked index configuration if an official site blocks scripted retrieval;
9. imports any additional dated official holdings or announced-roll CSVs placed under `public_roll\inputs`; and
10. writes normalized CSV/JSON evidence files under the timestamped runtime folder.

USCF's public holdings API supplies the current contract quantity and market value. The report preserves those reported values exactly, then calculates a separately labeled indicative roll-lot figure from the latest outgoing-contract quantity and the announced roll window. It is an estimate of the current book to be rolled, not a provider order instruction or guarantee of execution.

S&P currently blocks generic scripted PDF requests on some networks. This does not stop the report: the versioned official values remain bundled with their source URL, and the source-refresh status explicitly records the fallback. Invesco, iShares, and abrdn holdings remain explicit index targets or coverage gaps until an unrestricted current official file is available; the program does not invent those positions.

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

Raw provider files remain local and Git-ignored. The appendix will switch from an explicit gap or index target to `Reported fund holding` automatically when a dated file is present.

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
