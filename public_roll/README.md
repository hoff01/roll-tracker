# Public Roll Inputs

This directory contains versioned public index configuration and optional local provider inputs used by the combined report.

- `config/funds.json`: 16-vehicle passive/index-linked catalog, official product pages, and automatic public data routes.
- `config/index_methodologies.json`: roll-day rules and contract-calendar sources.
- `config/index_weights.json`: official 2026 S&P GSCI, BCOM/BCOMF3, BCOMCO4T, and BEMEWTR energy targets.
- `inputs/holdings`: optional dated official fund holdings CSVs for sources without an automatic route.
- `inputs/roll_schedules`: optional provider-announced schedule CSVs for sources without an automatic route.

The main `Run_Complete_Roll_Pull.bat` rebuilds this layer automatically. It refreshes official USCF, ProShares, Invesco, iShares, abrdn, WisdomTree, and Amundi sources, then combines them with public index calendars. BRNT and LYTR synthetic benchmark exposure stays separate from direct futures lots; GSG's benchmark look-through stays separate from its observed index-future overlay. Generated outputs are written to the timestamped runtime directory, not here.

Provider CSVs are ignored by Git. Name a holdings file `TICKER__YYYY-MM-DD__holdings.csv` so its fund and date are auditable.
