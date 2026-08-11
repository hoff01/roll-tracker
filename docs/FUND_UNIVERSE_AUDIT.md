# Fund Universe and Source-Certification Audit

Checked 2026-08-06. This is a public-source evidence certification for report construction. It is not a legal, accounting, audit, or investment certification.

## Certification classes

| Code | Evidence required | Quantity meaning |
| --- | --- | --- |
| A | Dated official direct futures holdings plus provider-announced roll dates | Reported current contract lots; indicative daily roll lots may be calculated from the announced window |
| B | Dated official direct futures holdings plus a published methodology calendar | Reported current contract lots; projected daily lots appear only for a confirmed outgoing and destination contract |
| B-DYNAMIC | Dated official direct futures holdings for a vehicle without a fixed public roll calendar | Current signed/long-flat lots and notional are reported; future roll dates, destinations, and daily lots remain unprojected until observed |
| C-OVERLAY | Dated official index-future overlay | The overlay contract and overlay lots are reported; component commodity lots are not applicable and are never allocated |
| C-SWAP | Official swap or index-equivalent exposure | The exposure structure is reported; direct component futures lots, counterparty hedges, and fund execution lots are not applicable and are never inferred |
| C-SYNTH | Official synthetic benchmark exposure and replication evidence | Benchmark weights and projected benchmark roll paths are reported; direct vehicle/counterparty futures lots are not disclosed and remain `N/A` |
| GAP | Current direct holdings evidence is unavailable or the configured public route cannot support a current look-through | No position is inferred; the run stays explicit about the missing evidence |

The runtime classification is written to `roll_data/coverage_certification.csv` and `roll_data/coverage_report.json`. A provider outage can temporarily move a vehicle to `GAP` without changing the configured universe.

## Configured evidence universe

| Class | Vehicles | Evidence boundary |
| --- | --- | --- |
| A | USO, BNO, USL, UGA, UNG, UNL, USCI | USCF official holdings API plus fund rows in the official 2026 roll-date CSV |
| B | UCO, SCO, DBO, DBE, DBC, BCI, BCD, COMT, SDCI | Official dated direct holdings plus published Bloomberg, DBIQ, S&P, BCOM, or SummerHaven methodology windows; SDCI has no row in the fetched 2026 USCF roll CSV |
| B-DYNAMIC | KMLM, COM, FTGC, PDBC | Official dated direct futures holdings, including PDBC's Cayman-subsidiary look-through; future roll timing and destination are dynamic and observed from successive files |
| C-OVERLAY | GSG, CMDY | Official iShares daily holdings files expose the fund-level index-future contract and quantity; no look-through lots are created |
| C-SWAP | HGER | Official swap/index-equivalent exposure; no direct crude-futures or counterparty-hedge lots are attributed to the fund |
| C-SYNTH | CRUD, HEAT, UGAS, AIGE, AIGO, BRNT, LYTR, CMOD | Official factsheets/product pages establish passive benchmark exposure and synthetic replication; direct vehicle and counterparty hedge futures lots are `N/A` |
| GAP / limited current evidence | NBCM, GCC | Dated official AUM supports ranking, but current direct commodity lots are not available from the configured evidence route and remain unquantified |

The current 33-vehicle evidence universe retains the previous 26 vehicles, adds six U.S.-listed crude-exposed ranking candidates, and adds CMOD as a non-U.S. synthetic evidence vehicle:

- `PDBC`: dated official USD AUM and Cayman-subsidiary look-through from Invesco. Current direct lots are usable when the live response or a recent official cache is available; timing and destinations remain unpublished and expiry-bounded rather than assigned to a proxy calendar.
- `HGER`: dated official USD AUM and swap/index-equivalent crude exposure; direct futures lots and counterparty hedges remain `N/A`.
- `FTGC`: dated official USD AUM plus current official futures rows; current lots can be observed, but no fixed future roll calendar or destination is manufactured.
- `SDCI`: dated USCF AUM and holdings plus the published SummerHaven methodology window; the fetched 2026 USCF annual roll CSV contains no SDCI row, so a numeric daily roll requires confirmed outgoing and destination contracts.
- `NBCM`: dated official SEC N-PORT assets evidence; the lagged filing is not treated as current holdings or next-30-day execution evidence.
- `GCC`: dated official WisdomTree U.S. product-page AUM; current lots remain unavailable until a verified dated U.S. holdings connector is implemented.
- `CMOD`: official Invesco factsheet, dated key-stats AUM, and dated swap-counterparty allocation establish passive synthetic BCOM exposure; it is outside the U.S. rank and direct/counterparty hedge futures lots remain `N/A`.

The previously retained natural-gas and dynamic-book additions remain:

- `UNG`: direct natural-gas lots plus USCF's announced five-day roll window.
- `UNL`: complete twelve-contract natural-gas ladder plus USCF's announced lead-contract replacement date.
- `KMLM`: signed WTI, ULSD, RBOB, and natural-gas lots from the official dated holdings CSV; dynamic roll dates remain unprojected.
- `COM`: long/flat WTI, ULSD, RBOB, and natural-gas positions from Direxion's stable official CSV; absent flat commodities are not fabricated.

Previously retained specialized additions remain:

- `CMDY`: Bloomberg Roll Select index-future overlay and official overlay quantity.
- `CRUD`: three-sleeve Bloomberg WTI Multi-Tenor benchmark exposure.
- `HEAT`: dedicated heating-oil benchmark exposure.
- `UGAS`: dedicated RBOB gasoline benchmark exposure.
- `AIGE`: Bloomberg energy basket including WTI, Brent, gasoil, heating oil, RBOB, and natural gas.
- `AIGO`: Bloomberg petroleum basket including WTI, Brent, gasoil, heating oil, and RBOB.

## Top-15 ranking and dynamic buffer

The ranking contract is narrower than the 33-fund appendix. The current catalog marks 21 funds eligible. A candidate must be U.S.-listed, commodity-focused, configured for WTI or Brent exposure, marked `aum_ranking_eligible`, and supported by dated official USD AUM. The code makes no FX conversion and no missing-AUM estimate. It sorts descending by AUM and reruns the selection from the complete eligible buffer each time. CMOD is Irish-domiciled and therefore remains in the wider evidence appendix even though its official USD AUM is larger than several ranked U.S. funds.

At the 2026-08-06 evidence snapshot, the supported order is:

| Rank | Fund | Dated official USD AUM | Current evidence boundary |
| ---: | --- | ---: | --- |
| 1 | PDBC | $6.330bn (2026-08-05) | Active Cayman-subsidiary look-through; current direct lots can enter U by expiry, while daily timing and destinations remain unpublished |
| 2 | HGER | $3.693bn (2026-08-06) | Swap/index-equivalent exposure, so direct futures and counterparty-hedge lots are `N/A` |
| 3 | FTGC | $2.996bn (2026-08-05) | Current direct futures lots observed; expiring contracts enter U by their hard deadline while daily timing and destinations remain unpublished |
| 4 | BCI | $2.981bn (2026-08-06) | Current direct holdings plus published BCOM methodology |
| 5 | USO | $1.670bn (2026-08-06) | Current direct holdings plus provider-announced schedule |
| 6 | DBC | $1.661bn (2026-08-05) | Current direct holdings plus dynamic DBIQ methodology window |
| 7 | COMT | $1.182bn (2026-08-06) | Current direct holdings; numeric roll waits for a confirmed contract change and destination |
| 8 | GSG | $903.63m (2026-08-06) | Fund-level index-future overlay; benchmark component lots are not inferred |
| 9 | SCO | $669.46m (2026-08-06) | Current direct holdings plus published Bloomberg Balanced WTI methodology |
| 10 | BNO | $598.65m (2026-08-06) | Current direct holdings plus provider-announced schedule |
| 11 | SDCI | $577.95m (2026-08-06) | Current direct holdings plus published SummerHaven methodology; no SDCI row appears in the fetched 2026 provider CSV, so destinations remain unquantified until confirmed |
| 12 | CMDY | $558.59m (2026-08-06) | Fund-level index-future overlay; component commodity lots are not inferred |
| 13 | NBCM | $424.76m (2026-05-31) | Lagged N-PORT assets evidence only; no current holdings or roll lots |
| 14 | BCD | $402.00m (2026-08-06) | Current direct holdings plus published BCOM 3 Month Forward methodology |
| 15 | UCO | $400.79m (2026-08-06) | Current direct holdings plus published Bloomberg Balanced WTI methodology |

`USCI` at $362.64m (2026-08-06) and `GCC` at $269.84m (2026-07-27) are the immediate buffers at that snapshot. `USL`, `DBO`, `DBE`, and `COM` remain eligible U.S.-listed crude-exposure candidates below the current 17-name cutoff set; they are not permanently excluded merely because their dated AUM is currently smaller. The buffer is therefore dynamic rather than a hard-coded substitute list: if official AUM changes, any eligible supported candidate can cross the cutoff. The report preserves each entrant's evidence class, so entering the top 15 never upgrades an unsupported, overlay, swap, or dynamic position into numeric direct lots.

Active management is not a blanket exclusion. PDBC, HGER, FTGC, NBCM, and GCC are included in the ranking pool because they meet the scope and AUM rules; their very different disclosure limits remain explicit. A current direct active/dynamic book may contribute an expiry-bounded `U` need when its exact contract expires inside the horizon, but no daily execution date or destination is invented. PDBC and FTGC have usable dated direct books; HGER is swap-equivalent, NBCM is lagged, and GCC lacks a current connector, so those limitations remain non-numeric. Conversely, a fund does not enter merely because it mentions commodities or publishes an AUM figure.

## Current-source checks behind the additions

| Vehicle | Current official evidence | Automated behavior |
| --- | --- | --- |
| UNG | USCF official holdings API and annual roll CSV | Refreshes the current gas contract, lots, weight/value, and announced window; daily lots are separately labeled indicative calculations |
| UNL | USCF official holdings API and annual roll CSV | Refreshes all twelve contracts and maps only the lead contract to the same delivery month one year forward on the announced date |
| KMLM | KraneShares product page and current dated full-holdings CSV | Discovers the current CSV, preserves signed energy lots/notional, and leaves future dates/destinations dynamic |
| COM | Direxion product page, stable `/holdings/COM.csv`, and official methodology | Refreshes the current long/flat energy book, reported lots/notional/weights, and leaves future dates/destinations dynamic |
| CMDY | iShares product page and daily `latest-holdings.csv` | Refreshes the index-future ticker, expiry, quantity, calculated notional weight, and AUM each connected run |
| CRUD | WisdomTree product page, official factsheet, and Bloomberg Multi-Tenor methodology | Refreshes the factsheet; keeps three equal WTI sleeves and projected paths; direct lots remain `N/A` |
| HEAT | WisdomTree product page and official factsheet | Refreshes the factsheet and standard BCOM heating-oil path; direct lots remain `N/A` |
| UGAS | WisdomTree product page and official factsheet | Refreshes the factsheet and standard BCOM RBOB path; direct lots remain `N/A` |
| AIGE | WisdomTree product page and official factsheet | Refreshes the factsheet; uses the dated official product-page component snapshot when Cloudflare blocks raw page access |
| AIGO | WisdomTree product page and official factsheet | Refreshes the factsheet; uses the dated official product-page component snapshot when Cloudflare blocks raw page access |
| PDBC | Invesco product page and holdings API with `underlying=true` | Refreshes dated AUM and official Cayman-subsidiary futures look-through; active positions due inside the horizon enter U, and no daily schedule is inferred |
| HGER | Harbor official product page and Quantix methodology | Preserves swap/index-equivalent exposure and methodology context without inventing direct fund futures lots |
| FTGC | First Trust official summary and dated holdings tables | Refreshes current futures rows and derives official AUM only from valid notional/weight pairs; forecasts remain observed-dynamic |
| SDCI | USCF official holdings API and SummerHaven methodology | Refreshes the current disclosed book; uses the published four-day month-end framework, but creates no announced or numeric daily lots without confirmed outgoing and destination contracts |
| NBCM | Neuberger Berman product disclosure and official SEC N-PORT filing | Uses dated assets evidence for ranking but does not carry lagged positions into current roll totals |
| GCC | WisdomTree U.S. product page | Uses dated official AUM for the buffer; current lots remain an explicit connector gap |
| CMOD | Invesco official factsheet, key-stats API, and swap-counterparty API | Refreshes passive BCOM benchmark exposure, dated USD AUM, and counterparty allocation; keeps direct and counterparty hedge futures lots `N/A` |

WisdomTree product pages can return Cloudflare HTTP 403 to raw automation even though they are public in a browser. The updater always refreshes the unrestricted official factsheet. For AUM and multi-component weights it attempts the official page first, then uses only the dated official fallback recorded in configuration and emits a warning. It does not relabel a stale snapshot as live.

## Excluded or watchlist vehicles

| Vehicle | Decision | Reason |
| --- | --- | --- |
| OILK, USE, PIT, WTIB, COMB | Unintegrated watchlist | Active status alone is not an exclusion. These names do not yet have the complete dated official AUM and current-evidence routing required by this build, so they are not silently added to the ranked buffer |
| UHN | Inactive | The former USCF heating-oil fund is absent from the current USCF product/roll universe; `HEAT` supplies current HO-specific rules-based coverage without reviving UHN |
| Legacy Teucrium `CRUD` | Inactive/name collision | The retained `CRUD` is the current WisdomTree WTI ETC, ISIN GB00B15KXV33—not the discontinued U.S. Teucrium vehicle |
| CMCI, CCRV | Watchlist | Public exposure is primarily swap/index-overlay based and does not add direct component lots; retain only after a reliable dated automated source is certified |
| PCOM/COMX | Watchlist | Passive BCOM coverage is material, but the public implementation mixes physical-metal ETCs and swaps and adds no direct energy lots beyond existing BCOM vehicles |
| Daily leveraged/short WisdomTree oil ETPs | Out of scope | Daily leverage/restrike objectives are not treated as major long-only index-roll vehicles |

## Methodology exception retained explicitly

The Bloomberg WTI Multi-Tenor methodology is internally inconsistent: Table 1 and its worked roll example identify business days 5-9, while nearby prose says the sixth through tenth business days. The implementation follows the explicit table and example, records the conflict in report warnings, and does not describe the projected dates as announced execution.

## Official URLs

- USCF 2026 roll dates: <https://secure.alpsinc.com/MarketingAPI/api/v1/Content/uscfinvestments/uscf-rolldates-commodities-2026.csv>
- UNG holdings: <https://www.uscfinvestments.com/holdings/ung>
- UNL holdings: <https://www.uscfinvestments.com/holdings/unl>
- KMLM: <https://kraneshares.com/etf/kmlm/>
- KMLM summary prospectus: <https://kraneshares.com/resources/compliance/2026_08_01_kmlm_summary.prospectus.pdf>
- COM: <https://www.direxion.com/product/auspice-broad-commodity-strategy-etf>
- COM official holdings CSV: <https://www.direxion.com/holdings/COM.csv>
- COM methodology: <https://www.direxion.com/uploads/COM-Methodology.pdf>
- PDBC: <https://www.invesco.com/us/en/financial-products/etfs/invesco-optimum-yield-diversified-commodity-strategy-no-k-1-etf.html>
- HGER: <https://www.harborcapital.com/etf/hger/>
- Quantix Commodity Index methodology: <https://www.harborcapital.com/static/089a13b0209bb1cba4ba8b4bcb2f2bbe/Quantix_commodity_index_methodology.pdf>
- FTGC holdings: <https://www.ftportfolios.com/Retail/Etf/EtfHoldings.aspx?Ticker=FTGC>
- SDCI holdings: <https://www.uscfinvestments.com/holdings/sdci>
- SDCI methodology: <https://summerhavenindex.com/assets/SDCI-IndexMethodology.pdf>
- NBCM SEC N-PORT snapshot: <https://www.sec.gov/Archives/edgar/data/1506001/000141036826075470/0001410368-26-075470-index.html>
- GCC: <https://www.wisdomtree.com/us/products/alternative/gcc>
- CMOD: <https://www.invesco.com/ch/en/financial-products/etfs/invesco-bloomberg-commodity-ucits-etf.html>
- CMOD factsheet: <https://www.invesco.com/content/dam/invesco/emea/en/product-documents/etf/share-class/factsheet/IE00BD6FTQ80_factsheet_en.pdf>
- CMDY: <https://www.ishares.com/us/products/292741/ishares-bloomberg-roll-select-commodity-strategy-etf-f_4>
- CRUD: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-wti-crude-oil>
- HEAT: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-heating-oil>
- UGAS: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-gasoline>
- AIGE: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-energy>
- AIGO: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-petroleum>
- Bloomberg Multi-Tenor methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-Multi-Tenor-Index-Methodology1.pdf>
- Bloomberg Balanced WTI methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-Commodity-Balanced-WTI-Crude-Oil-Index-Methodology.pdf>
- Bloomberg Global Commodity Future Tracker methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-Global-Commodity-Future-Tracker-Indices.pdf>
- Bloomberg U.S.-Traded Energy Tracker methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-US-Traded-Energy-Commodity-Futures-Tracker-Indices.pdf>
- Bloomberg Equal-Weighted Sector Commodity methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-EW-Sector-Commodity-Index-Methodology.pdf>
