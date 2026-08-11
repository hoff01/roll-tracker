# Desktop Market-Data Contract

The application uses the local Python Desktop API and synchronous reference and historical-data requests.

## Session

```text
Host: localhost
Port: 8194
Service: //blp/refdata
```

Session startup, service opening, request timeouts, security errors, field exceptions, and final response handling are surfaced explicitly.

## ReferenceDataRequest

| Field | Purpose |
| --- | --- |
| `FUT_CHAIN` | Current individual-contract chain discovery from a generic ticker |
| `FUT_LAST_TRADE_DT` | Preferred exact front-contract last-trade date |
| `LAST_TRADEABLE_DT` | Trading-expiry fallback |
| `FUT_DLV_DT_LAST` | Diagnostic delivery-date context only; never used as the roll expiry |
| `FUT_MONTH_YEAR` | Delivery-month identity and alias deduplication |
| `ID_BB_GLOBAL` | Security identity and alias deduplication |
| `SECURITY_NAME` | Diagnostics and validation context |
| `EXCH_CODE` | Diagnostics and validation context |

## HistoricalDataRequest

| Field | Purpose |
| --- | --- |
| `OPEN_INT` | Daily open interest for exact dated contracts and configured front/second generic pairs |

Requests use daily periodicity, explicit start/end dates, and no non-trading-day fill. Returned observations are preserved in the licensed runtime CSV.

The optional public-roll audit snapshot also requests reference fields for `BCOMCO4T Index` and `BRNT LN Equity`, alongside the configured BCOM, BEMEWTR, BCI, BCD, and LYTR references. Those entitlement-dependent fields are enrichment only; official public sources remain controlling.

## Product ticker candidates

`config/products.toml` is the executable source of truth. The defaults are:

| Report product | Front generic candidates | Explicit deferred generic | Dated roots | OI profile |
| --- | --- | --- | --- | --- |
| Heating Oil | `HO1 Comdty` | - | `HO` | standard |
| Gasoil | `QS1 Comdty`, `GO1 Comdty` | - | `QS`, `GO` | standard |
| Brent | `CO1 Comdty` | - | `CO` | standard |
| Gulf Coast Up-Down | `UDS1 Comdty` | `UDS2 Comdty` | `UDS` | fixed front / building deferred |
| Gulf Coast Jet Up-Down | `WU1 Comdty` | `WU2 Comdty` | `WU` | fixed front / building deferred |
| RBOB | `XB1 Comdty` | - | `XB` | standard |
| Natural Gas | `NG1 Comdty` | - | `NG` | standard |
| WTI | `CL1 Comdty` | - | `CL` | standard |

The first generic candidate that resolves a usable family selects the corresponding dated root. Chain members are restricted to monthly outright tickers matching the configured root/month/year pattern. If chain discovery is unavailable, generated one-digit and two-digit year candidates are queried and deduplicated by global security identity. Only contracts with a true last-trade field are retained.

For each enabled product, the first three unexpired dated contracts carry their own delivery month, last-trade date, and daily `OPEN_INT`. The latest common front/deferred observation sets the product as-of date; the report then takes each of the three contracts' OI on that date, or labels a missing third-contract observation unavailable. These are exact market-contract fields—not inferred ETF holdings and not an amount asserted to require rolling.

The timestamped `data\product_roll_pressure.json` and `.csv` repeat these Bloomberg fields beside independently matched ranked-fund lots in `front_three_contracts`. Matching uses normalized product plus delivery month; it does not convert market OI into fund lots. Each contract row separates provider-announced (`A`) and published-methodology (`M`) estimates from residual observed direct inventory (`U`) that must roll or exit by contract expiry. Product totals report A/M/U and all-in need for both month-end and the next 30 days, list each U fund/contract/deadline, and retain unknown/not-applicable fund counts. U is expiry-bounded inventory, not a guessed daily execution schedule.

For `UDS1`/`UDS2` and `WU1`/`WU2`, both generics are requested together. When generic expiry references are available, the code verifies that they match the selected current dated front and second contracts. Direct generic `OPEN_INT` is pulled across the current roll and the six immediately preceding completed monthly roll windows. Each observation is mapped to the dated contract pair active on that date, preserving specific chart labels and exact expiry alignment while using recent generic history. The six-month treatment replaces annual seasonality due to thinness in historical swap OI data.

## Troubleshooting on the terminal

When one product fails while the session works, verify the configured generic ticker, chain, and fields on the same logged-in account. For an explicit pair, confirm that both the `1` and `2` generic return daily `OPEN_INT` and resolve to consecutive monthly contracts.
