# Fund Universe and Source-Certification Audit

Checked 2026-08-06. This is a public-source evidence certification for report construction. It is not a legal, accounting, audit, or investment certification.

## Certification classes

| Code | Evidence required | Quantity meaning |
| --- | --- | --- |
| A | Dated official direct futures holdings plus provider-announced roll dates | Reported current contract lots; indicative daily roll lots may be calculated from the announced window |
| B | Dated official direct futures holdings plus a published methodology calendar | Reported current contract lots; projected daily lots appear only for a confirmed outgoing and destination contract |
| C-OVERLAY | Dated official index-future overlay | The overlay contract and overlay lots are reported; component commodity lots are not applicable and are never allocated |
| C-SYNTH | Official synthetic benchmark exposure and replication evidence | Benchmark weights and projected benchmark roll paths are reported; direct vehicle/counterparty futures lots are not disclosed and remain `N/A` |
| GAP | A required current public source was unavailable | No position is inferred; the run stays explicit about the missing evidence |

The runtime classification is written to `roll_data/coverage_certification.csv` and `roll_data/coverage_report.json`. A provider outage can temporarily move a vehicle to `GAP` without changing the configured universe.

## Retained core universe

| Class | Vehicles | Evidence boundary |
| --- | --- | --- |
| A | USO, BNO, USL, UGA, USCI | USCF official holdings API plus the official 2026 roll-date CSV |
| B | UCO, SCO, DBO, DBE, DBC, BCI, BCD, COMT | Official dated direct holdings plus published Bloomberg, DBIQ, S&P, or BCOM methodology windows |
| C-OVERLAY | GSG, CMDY | Official iShares daily holdings files expose the fund-level index-future contract and quantity; no look-through lots are created |
| C-SYNTH | CRUD, HEAT, UGAS, AIGE, AIGO, BRNT, LYTR | Official factsheets/product pages establish passive benchmark exposure and synthetic replication; direct futures lots are `N/A` |

The current 22-vehicle universe therefore contains every previously retained vehicle plus six additions:

- `CMDY`: Bloomberg Roll Select index-future overlay and official overlay quantity.
- `CRUD`: three-sleeve Bloomberg WTI Multi-Tenor benchmark exposure.
- `HEAT`: dedicated heating-oil benchmark exposure.
- `UGAS`: dedicated RBOB gasoline benchmark exposure.
- `AIGE`: Bloomberg energy basket including WTI, Brent, gasoil, heating oil, RBOB, and natural gas.
- `AIGO`: Bloomberg petroleum basket including WTI, Brent, gasoil, heating oil, and RBOB.

## Current-source checks behind the additions

| Vehicle | Current official evidence | Automated behavior |
| --- | --- | --- |
| CMDY | iShares product page and daily `latest-holdings.csv` | Refreshes the index-future ticker, expiry, quantity, calculated notional weight, and AUM each connected run |
| CRUD | WisdomTree product page, official factsheet, and Bloomberg Multi-Tenor methodology | Refreshes the factsheet; keeps three equal WTI sleeves and projected paths; direct lots remain `N/A` |
| HEAT | WisdomTree product page and official factsheet | Refreshes the factsheet and standard BCOM heating-oil path; direct lots remain `N/A` |
| UGAS | WisdomTree product page and official factsheet | Refreshes the factsheet and standard BCOM RBOB path; direct lots remain `N/A` |
| AIGE | WisdomTree product page and official factsheet | Refreshes the factsheet; uses the dated official product-page component snapshot when Cloudflare blocks raw page access |
| AIGO | WisdomTree product page and official factsheet | Refreshes the factsheet; uses the dated official product-page component snapshot when Cloudflare blocks raw page access |

WisdomTree product pages can return Cloudflare HTTP 403 to raw automation even though they are public in a browser. The updater always refreshes the unrestricted official factsheet. For AUM and multi-component weights it attempts the official page first, then uses only the dated official fallback recorded in configuration and emits a warning. It does not relabel a stale snapshot as live.

## Excluded or watchlist vehicles

| Vehicle | Decision | Reason |
| --- | --- | --- |
| OILK, PDBC, USE, FTGC, PIT, WTIB, SDCI | Excluded | Official disclosures classify these as active/discretionary strategies, outside the requested rules-based/index-linked core |
| UHN | Inactive | The former USCF heating-oil fund is absent from the current USCF product/roll universe; `HEAT` supplies current HO-specific rules-based coverage without reviving UHN |
| Legacy Teucrium `CRUD` | Inactive/name collision | The retained `CRUD` is the current WisdomTree WTI ETC, ISIN GB00B15KXV33—not the discontinued U.S. Teucrium vehicle |
| COM | Watchlist | Rules-based Direxion/Auspice vehicle, but a stable unrestricted automated official holdings endpoint was not certified in this pass |
| CMCI, CCRV | Watchlist | Public exposure is primarily swap/index-overlay based and does not add direct component lots; retain only after a reliable dated automated source is certified |
| PCOM/COMX | Watchlist | Passive BCOM coverage is material, but the public implementation mixes physical-metal ETCs and swaps and adds no direct energy lots beyond existing BCOM vehicles |
| Daily leveraged/short WisdomTree oil ETPs | Out of scope | Daily leverage/restrike objectives are not treated as major long-only index-roll vehicles |

## Methodology exception retained explicitly

The Bloomberg WTI Multi-Tenor methodology is internally inconsistent: Table 1 and its worked roll example identify business days 5-9, while nearby prose says the sixth through tenth business days. The implementation follows the explicit table and example, records the conflict in report warnings, and does not describe the projected dates as announced execution.

## Official URLs

- USCF 2026 roll dates: <https://secure.alpsinc.com/MarketingAPI/api/v1/Content/uscfinvestments/uscf-rolldates-commodities-2026.csv>
- CMDY: <https://www.ishares.com/us/products/292741/ishares-bloomberg-roll-select-commodity-strategy-etf-f_4>
- CRUD: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-wti-crude-oil>
- HEAT: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-heating-oil>
- UGAS: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-gasoline>
- AIGE: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-energy>
- AIGO: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-petroleum>
- Bloomberg Multi-Tenor methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-Multi-Tenor-Index-Methodology1.pdf>
