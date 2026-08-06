# Public Roll Inputs

This directory contains versioned public index configuration and optional local provider inputs used by the combined report.

- `config/funds.json`: 14-vehicle catalog and official source pages.
- `config/index_methodologies.json`: roll-day rules and contract-calendar sources.
- `config/index_weights.json`: official 2026 S&P GSCI and BCOM energy targets.
- `inputs/holdings`: optional dated official fund holdings CSVs for sources without an automatic route.
- `inputs/roll_schedules`: optional provider-announced schedule CSVs for sources without an automatic route.

The main `Run_Complete_Roll_Pull.bat` rebuilds this layer automatically. It refreshes official USCF holdings and roll dates plus official ProShares holdings, then combines them with the public index calendars. Generated outputs are written to the timestamped runtime directory, not here.

Provider CSVs are ignored by Git. Name a holdings file `TICKER__YYYY-MM-DD__holdings.csv` so its fund and date are auditable.
