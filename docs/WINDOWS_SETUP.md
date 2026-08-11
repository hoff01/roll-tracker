# Windows Deployment and Operations

## First deployment

1. Copy or clone the repository to the Windows Bloomberg workstation.
2. Confirm 64-bit Python 3.12 is installed and available through `py` or `python`. Python 3.11 and 3.13 are supported fallbacks; Python 3.14 is not used.
3. Open Bloomberg Terminal and log in.
4. Open classic Outlook desktop and confirm the intended sending account works.
5. Copy `config\email_recipients.example.txt` to `config\email_recipients.txt`, then replace the placeholder. The live recipient file is Git-ignored.
6. Double-click `Complete_Roll_Pull.bat` and choose `1` to confirm the printed product order without Bloomberg or Outlook.
7. Run the same BAT and choose `2` to inspect the synthetic-OI Outlook draft. The public holdings and roll-date layer still refreshes live.
8. Run the same BAT and choose `3` to inspect a live-data Outlook draft without sending, or choose `4` to build the live report without Outlook.
9. Only after those checks are correct, choose `5` and type `SEND` for production delivery.

## Managed paths

```text
Python environment: %USERPROFILE%\pyenvs\complete-roll-pull
Runtime root:       %LOCALAPPDATA%\CompleteRollPull
Latest-run pointer: %LOCALAPPDATA%\CompleteRollPull\latest_run.txt
Logs:               %LOCALAPPDATA%\CompleteRollPull\logs
```

Set `COMPLETE_ROLL_PULL_RUNTIME_ROOT` before running the BAT if a different user-local output root is required. The older `PACE_OF_ROLL_RUNTIME_ROOT` name remains accepted for backward compatibility.

Each timestamped run contains the combined PDF, HTML preview, six inline commodity images, normalized public roll/holdings files, `roll_intelligence_report.json`, `data\product_roll_pressure.json`, `data\product_roll_pressure.csv`, public-source retrieval status, and a complete manifest. No provider token or raw provider HTML is retained.

## Bloomberg unavailable

The real-data actions in the launcher make one immediate attempt and three retries, ten minutes apart. Leave the command window open, start/log into Bloomberg, and the next attempt will proceed. After all attempts fail, the BAT pauses and prints the log location.

The Bloomberg session connection is capped at 10 seconds. After the session is
ready, every reference and history request prints its exact Bloomberg securities
(for example, `HOU6 Comdty, HOV6 Comdty, HOX6 Comdty`), requested fields, and
date range. A slow field response prints a progress line every five seconds and
fails after the configured 120-second request timeout, so a request should never
look like an unexplained connection freeze.

## Outlook unavailable

The package requires classic Outlook COM automation. If only the new Outlook app is installed, switch to/install classic Outlook. Test mode calls `Display()` and production calls `Send()` directly.

Before either action, the application attaches to an open Classic Outlook instance or asks Windows to start it. When Outlook remains unavailable, it waits five minutes and retries three more times before failing. Leave the command window open and start Classic Outlook; the next attempt will continue automatically. Defaults are `outlook_retry_count = 3` and `outlook_retry_seconds = 300` in `config\settings.toml`.

Retries stop at the availability boundary. The application never automatically creates a second message after `Send()` has been invoked because a COM error at that point cannot prove that Outlook did not already accept the first message.

## Stale or incomplete Bloomberg data

Outlook is not invoked when the latest common front/deferred OI is too old, product dates are out of sync, any configured page image fails validation, or the run directory does not contain exactly one valid combined PDF. Validation requires exactly three live contract identities for every enabled OI product, unique fund rows that reconcile to each product total, reconciled daily A/M totals, every ordered commodity page, and every fund appendix entry. The command window and log show the product/date or report asset that failed. Defaults are controlled by `max_data_age_business_days` and `max_product_date_spread_business_days` in `config\settings.toml`.

## Product catalog

Edit `config\products.toml` to add contracts, change their common names, disable them, or switch the order used by both the PDF and Outlook body. The `report_order` list controls enablement and ordering; each key points to one `[products.<key>]` block. Run `Complete_Roll_Pull.bat check` after each edit. See `docs\PRODUCT_CATALOG.md` for the copyable recipe.

## Environment repair

The PowerShell bootstrapper validates the exact venv interpreter. If `python -m pip` fails, it runs that interpreter's `python -m ensurepip --upgrade`. If pip still fails, it verifies the path is beneath `%USERPROFILE%\pyenvs` and recreates only `complete-roll-pull`.

Standard dependencies come from PyPI. Bloomberg's `blpapi` is deliberately installed in a separate command from Bloomberg's official Python package index, so that private index is never used to resolve unrelated packages:

```powershell
%USERPROFILE%\pyenvs\complete-roll-pull\Scripts\python.exe -m pip install --upgrade --index-url=https://blpapi.bloomberg.com/repository/releases/python/simple/ -r requirements-bloomberg.txt
```

Do not shorten the index to `https://bloomberg.com`; that address is a website, not a pip package repository. The launcher tracks both requirements files and automatically refreshes the environment when either changes or when an installed dependency cannot be imported.

To force a clean environment manually, it is safe to remove only:

```text
%USERPROFILE%\pyenvs\complete-roll-pull
```

The next `Complete_Roll_Pull.bat` run recreates it with Python 3.12 when available, otherwise 3.11 or 3.13. Do not delete `%USERPROFILE%\pyenvs` as a whole because other projects may use sibling environments.

## Optional Task Scheduler command

For later scheduling, call PowerShell directly so there is no interactive `pause`:

```text
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "C:\path\complete roll pull\scripts\run_windows.ps1" -EmailMode send
```

Run only when the user is logged on because both Bloomberg Desktop API and Outlook use the interactive desktop profile.
