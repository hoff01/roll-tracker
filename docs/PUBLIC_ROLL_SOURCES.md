# Public Roll Sources and Coverage

Checked 2026-08-06. Source URLs are official provider, index-owner, or SEC locations. The production evidence universe contains 33 vehicles, including 21 eligible U.S.-listed commodity-focused crude-exposure ranking candidates. The page selects its current top 15 dynamically. The dated 2026-08-06 cutoff set consists of those 15 plus the next two buffers, USCI and GCC; four smaller eligible funds remain candidates below that cutoff. Active management is not a blanket exclusion, and every vehicle keeps the evidence limit of its actual public disclosure. The full ranked, buffer, wider-universe, and watchlist audit is in `FUND_UNIVERSE_AUDIT.md`.

## Automatically refreshed or calculated

| Source | Data used | Update mode |
| --- | --- | --- |
| USCF official holdings API | Dated contract, quantity/lots, market value, portfolio weight, and supported AUM for USO, BNO, USL, UGA, UNG, UNL, USCI, and SDCI | Refreshed and normalized each connected run; the public site token is read in memory and never stored |
| USCF official annual roll CSV | Provider-announced roll windows, including UNG/UNL dates and fund-level USCI/SDCI windows when published | Refreshed and normalized each connected run |
| ProShares official fund pages | Dated futures and index-swap holdings plus dated official AUM for UCO and SCO | Read from the public holdings snapshot each connected run; `netAssets` is accepted only with its official price as-of date |
| Invesco official holdings service | Dated futures, weights, book values, expiries, quantities, and supported AUM for DBO, DBE, DBC, and PDBC | Refreshed and normalized each connected run; PDBC is requested with `underlying=true` for official Cayman-subsidiary look-through and may use only a dated official cache no more than seven days old |
| Invesco CMOD factsheet, key-stats API, and swap-counterparty API | Passive synthetic BCOM exposure, dated USD AUM, four itemized energy benchmark weights, and dated swap-counterparty allocation | Refreshed each connected run; the unitemized energy remainder stays explicit and direct fund/counterparty hedge futures lots remain `N/A` |
| iShares official product pages and holdings CSVs | Dated AUM; GSG and CMDY index-future overlays; COMT's direct futures book | Refreshed each connected run; overlay quantities are never allocated to commodity components, and COMT daily lots remain unprojected until a destination change is confirmed |
| KraneShares KMLM product page and holdings CSV | Dated signed WTI, ULSD, RBOB, and natural-gas lots and notional | Discovers the current dated official CSV on each connected run; future roll dates and destinations remain observed-dynamic |
| Direxion COM holdings CSV | Dated long/flat WTI, ULSD, RBOB, and natural-gas lots, reported notional, and holdings percent | Pulls the stable official CSV each connected run; absent flat markets are not fabricated and dynamic future dates remain blank |
| Harbor HGER product page and Quantix methodology | Dated official AUM and swap/index-equivalent crude exposure | Preserves methodology context but never converts swap exposure, AUM, or counterparty hedges into direct futures lots |
| First Trust FTGC summary and holdings pages | Dated official AUM and current published futures rows | Current lots are observed; future timing and destinations remain dynamic because no fixed provider roll schedule is published |
| Neuberger Berman NBCM disclosures and SEC N-PORT | Dated official assets snapshot and lagged regulatory evidence | AUM can support ranking, but lagged filing positions are not treated as current contracts, current lots, or next-30-day execution evidence |
| WisdomTree U.S. GCC product page | Dated official AUM and product scope | AUM can support the ranking buffer; current direct holdings remain unavailable until a verified dated U.S. holdings connector exists |
| abrdn official daily-holdings service | Dated contract ticker, weight, market value, lots, and fund AUM for BCI and BCD | Request parameters are derived from each official fund page, then the official JSON response is normalized |
| Amundi official monthly LYTR factsheet | Current BEMEWTR benchmark energy weights and fund AUM | The updater tries recent official month ends and parses the newest available PDF; synthetic replication is kept explicit |
| WisdomTree official product pages and factsheets | CRUD, HEAT, UGAS, AIGE, AIGO, and BRNT benchmark exposure, vehicle structure, and dated AUM | Factsheets refresh each connected run; product-page AUM/components refresh when raw HTTP is available, otherwise the dated last-verified official snapshot is explicit; direct futures lots are `N/A` because the vehicles use synthetic replication |
| S&P GSCI methodologies and 2026 weights | Fifth-ninth business-day windows, designated contracts, and six energy-component targets | Calculated each run; official PDF retrieval attempted |
| Bloomberg Commodity Index methodology | BCOM and BCOM 3 Month Forward sixth-tenth-business-day windows, contract calendars, and 2026 targets | Calculated each run; official PDF fetched and hashed when reachable |
| Bloomberg Multi-Tenor methodology | CRUD's three equal WTI sleeves and explicit table/example roll days 5-9 | Calculated each run; the document's conflicting sixth-tenth prose is retained as a warning, not silently resolved |
| Bloomberg Energy and Metals Equal-Weighted methodology | Four equal-weighted energy components and a 25%-per-day roll on the first four business days | Calculated each run; official PDF fetched and hashed when reachable |
| Bloomberg Balanced WTI methodology | Three one-third WTI sleeves; 50%/50% on NYMEX business days two and three using the official Table 3 paths | Calculated each run; current official UCO/SCO holdings quantify effective sleeves, unchanged sleeves remain zero, and leveraged/inverse daily resets keep the estimate indicative |
| Bloomberg tracker and equal-weighted sector methodologies | Global Commodity Future Tracker, U.S.-Traded Energy 3-Day Tracker, and Equal-Weighted Sector pre-roll/standard-roll calendars | Stored as reference-only sources; no events or lots are assigned until an official fund explicitly names the relevant index |
| Current DBIQ rules disclosed in Invesco's SEC filing | First-business-day replacement test and second-sixth-business-day roll window for DBO, DBE, and DBC | Calculated each run; current holdings identify the active contract while an unannounced destination stays blank |
| Bloomberg Desktop API, when entitled | Optional audit snapshot for BEMEWTR, BCOM/BCOMF3, LYTR, BCI, and BCD | Enrichment only; any unavailable field or session leaves the public-source report operational |

Official links:

- USCF holdings: <https://www.uscfinvestments.com/holdings/uso>
- USCF roll resources: <https://www.uscfinvestments.com/resources/uso>
- USCF UNG holdings: <https://www.uscfinvestments.com/holdings/ung>
- USCF UNL holdings: <https://www.uscfinvestments.com/holdings/unl>
- ProShares UCO: <https://www.proshares.com/our-etfs/leveraged-and-inverse/UCO>
- ProShares SCO: <https://www.proshares.com/our-etfs/leveraged-and-inverse/SCO>
- Invesco DBC: <https://www.invesco.com/us/en/financial-products/etfs/invesco-db-commodity-index-tracking-fund.html>
- Invesco DBE: <https://www.invesco.com/us/en/financial-products/etfs/invesco-db-energy-fund.html>
- Invesco DBO: <https://www.invesco.com/us/en/financial-products/etfs/invesco-db-oil-fund.html>
- Invesco CMOD: <https://www.invesco.com/ch/en/financial-products/etfs/invesco-bloomberg-commodity-ucits-etf.html>
- Invesco CMOD factsheet: <https://www.invesco.com/content/dam/invesco/emea/en/product-documents/etf/share-class/factsheet/IE00BD6FTQ80_factsheet_en.pdf>
- Current Invesco/DBIQ filing: <https://www.sec.gov/Archives/edgar/data/1328237/000119312526083563/dbc-20251231.htm>
- GSG: <https://www.ishares.com/us/products/239757/ishares-sp-gsci-commodityindexed-trust-fund>
- COMT: <https://www.ishares.com/us/products/270319/ishares-commodity-etf>
- CMDY: <https://www.ishares.com/us/products/292741/ishares-bloomberg-roll-select-commodity-strategy-etf-f_4>
- KMLM: <https://kraneshares.com/etf/kmlm/>
- KMLM summary prospectus: <https://kraneshares.com/resources/compliance/2026_08_01_kmlm_summary.prospectus.pdf>
- COM: <https://www.direxion.com/product/auspice-broad-commodity-strategy-etf>
- COM holdings CSV: <https://www.direxion.com/holdings/COM.csv>
- COM methodology: <https://www.direxion.com/uploads/COM-Methodology.pdf>
- PDBC: <https://www.invesco.com/us/en/financial-products/etfs/invesco-optimum-yield-diversified-commodity-strategy-no-k-1-etf.html>
- HGER: <https://www.harborcapital.com/etf/hger/>
- Quantix Commodity Index methodology: <https://www.harborcapital.com/static/089a13b0209bb1cba4ba8b4bcb2f2bbe/Quantix_commodity_index_methodology.pdf>
- FTGC holdings: <https://www.ftportfolios.com/Retail/Etf/EtfHoldings.aspx?Ticker=FTGC>
- SDCI holdings: <https://www.uscfinvestments.com/holdings/sdci>
- SDCI methodology: <https://summerhavenindex.com/assets/SDCI-IndexMethodology.pdf>
- NBCM SEC N-PORT snapshot: <https://www.sec.gov/Archives/edgar/data/1506001/000141036826075470/0001410368-26-075470-index.html>
- GCC: <https://www.wisdomtree.com/us/products/alternative/gcc>
- BCI: <https://www.aberdeeninvestments.com/en-us/investor/funds/view-all-funds/abrdn-bloomberg-all-commodity-strategy-k-1-free-etf-us0032611040?tab=holdingsTab>
- BCD: <https://www.aberdeeninvestments.com/en-us/investor/funds/view-all-funds/abrdn-bloomberg-all-commodity-longer-dated-strategy-k-1-free-etf-us0032612030?tab=holdingsTab>
- LYTR factsheets: <https://www.amundietf.com/pdfDocuments/monthly-factsheet/LU1829218749/ENG/LUX/RETAIL/ETF/20260630>
- WisdomTree CRUD: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-wti-crude-oil>
- WisdomTree HEAT: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-heating-oil>
- WisdomTree UGAS: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-gasoline>
- WisdomTree AIGE: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-energy>
- WisdomTree AIGO: <https://www.wisdomtree.com/gb/products/commodities/wisdomtree-petroleum>
- WisdomTree BRNT: <https://www.wisdomtree.com/nl/products/commodities/wisdomtree-brent-crude-oil>
- WisdomTree BRNT factsheet: <https://dataspanapi.wisdomtree.com/pdr/documents/FACTSHEET/CSL/EU/EN-GB/JE00B78CGV99>
- Bloomberg Commodity 4 Week Total Return methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-Commodity-4-Week-Total-Return-Index-Methodology.pdf>
- S&P GSCI index and current documents: <https://www.spglobal.com/spdji/en/indices/commodities/sp-gsci/>
- S&P GSCI methodology: <https://www.spglobal.com/spdji/en/documents/methodologies/methodology-sp-gsci.pdf>
- S&P commodity index calendar policy: <https://www.spglobal.com/spdji/en/documents/index-policies/sp-commodities-indices-policies-practices.pdf>
- S&P GSCI 2026 weights: <https://www.spglobal.com/spdji/en/documents/indexnews/announcements/20251106-1480756/1480756_spgsci2026cpwindexannouncement.pdf>
- S&P GSCI Dynamic Roll methodology: <https://www.spglobal.com/spdji/en/documents/methodologies/methodology-sp-gsci-dynamic-roll.pdf>
- Bloomberg Commodity Index methodology: <https://assets.bbhub.io/professional/sites/27/BCOM-Methodology-FEB-2026.pdf>
- Bloomberg Balanced WTI methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-Commodity-Balanced-WTI-Crude-Oil-Index-Methodology.pdf>
- Bloomberg Global Commodity Future Tracker methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-Global-Commodity-Future-Tracker-Indices.pdf>
- Bloomberg U.S.-Traded Energy Tracker methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-US-Traded-Energy-Commodity-Futures-Tracker-Indices.pdf>
- Bloomberg Equal-Weighted Sector Commodity methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-EW-Sector-Commodity-Index-Methodology.pdf>
- Bloomberg Futures Tracker base methodology: <https://assets.bbhub.io/professional/sites/10/Bloomberg-Futures-Tracker-Indices-Methodology.pdf>
- Bloomberg Futures Tracker ticker-change notice: <https://assets.bbhub.io/professional/sites/27/Bloomberg-Futures-Tracker-Indices-Name-and-Ticker-Changes.pdf>
- Bloomberg Multi-Tenor methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-Multi-Tenor-Index-Methodology1.pdf>
- Bloomberg Energy and Metals Equal-Weighted methodology: <https://data.bloomberglp.com/professional/sites/10/Bloomberg-Energy-and-Metals-EW-Index-Methodology-Document.pdf>
- LME trading calendar 2025-2035: <https://www.lme.com/-/media/files/trading/lme-trading-calendar-2025-2035.pdf>
- BEMEWTR index page: <https://www.bloomberg.com/professional/products/indices/quote/BEMEWTR:IND>

S&P may return HTTP 403 to a generic Python request even though the document is public in a browser. Such a response is recorded as `unavailable_using_bundled_verified_config`; it does not silently become a successful refresh.

## Fund universe

- USCF: USO, BNO, USL, UGA, UNG, UNL, USCI, SDCI
- ProShares: UCO, SCO
- Invesco: DBO, DBE, DBC, PDBC, CMOD
- iShares: GSG, COMT, CMDY
- KraneShares: KMLM
- Direxion: COM
- abrdn: BCI, BCD
- Harbor: HGER
- First Trust: FTGC
- Neuberger Berman: NBCM
- WisdomTree: CRUD, HEAT, UGAS, AIGE, AIGO, BRNT
- WisdomTree U.S.: GCC
- Amundi: LYTR

Every configured vehicle has an official evidence route, but not every route exposes current direct lots. NBCM's current book and GCC's current machine-ingested holdings remain explicit unsupported gaps. PDBC's current official subsidiary look-through is used when available and otherwise may reuse only a dated official cache no more than seven days old. CMOD's official evidence confirms synthetic unfunded-swap replication, so direct and counterparty hedge futures lots are structurally `N/A`, not missing. A temporary provider outage remains explicit in `public_source_status.json`; it never causes the program to fabricate a position. Invesco, KraneShares, and Direxion may reuse only a dated official local snapshot no more than seven calendar days old, labeled `reused_recent_official_cache` with the original live error and cache path.

## Evidence rules

1. `observed_holdings` requires a dated official portfolio file.
2. `observed_holdings_reported_notional` identifies a direct official book whose provider labels futures value as notional rather than accounting market value.
3. `observed_from_holdings` means timing and destination are detected from successive dated files; it is not a projected roll schedule.
4. `observed_index_future_overlay` identifies GSG's or CMDY's actual index-future holding; overlay quantities are never allocated across underlying commodities.
5. `benchmark_component_weight_synthetic_replication` identifies WisdomTree, LYTR, or CMOD benchmark exposure; direct vehicle and counterparty hedge futures quantities are shown as not applicable.
6. `overlay_or_swap_equivalent` identifies HGER's fund exposure; direct fund futures lots and counterparty hedges are not applicable and are never inferred.
7. A parent-fund subsidiary interest, lagged N-PORT filing, or product-page snapshot does not establish a current look-through futures book.
8. `provider_announced` requires an exact official schedule. A lot figure calculated from that schedule and the latest book is still an estimate, not an announced order.
9. `official_annual_target_weight` and `official_methodology_target_weight` describe index targets, not linked-fund holdings.
10. `projected_methodology` is a calculated window, not proof of trading.
11. Dynamic or optimum-yield destination selection stays unknown until a current official file identifies it.
12. Provider-reported current lots and book values/notional remain distinct from calculated indicative roll lots or per-day figures.
13. Automatically normalized provider data stays in the timestamped local run; raw Bloomberg data is not committed.
14. The today-plus-next-five matrix covers petroleum and natural gas but emits daily numbers only for confirmed effective outgoing paths. Dynamic unconfirmed paths show `TBD`; index-overlay, swap-equivalent, and synthetic quantities show `N/A`; unchanged designated contracts are omitted from the active-roll table.
15. The top-15 rank uses dated official USD AUM only. Ranking does not upgrade an evidence class or make an unsupported lot numeric.
16. Bloomberg front/second OI is market open interest, not the amount required to roll. Fund lots are matched separately by product and delivery month.
17. Thirty-day totals are gross outgoing lots across the ranked scope; provider-announced estimates (`A`) and published-methodology projections (`M`) remain separately identified, and long/inverse books are not netted.
18. `U` is residual dated direct inventory whose exact exchange contract expires inside the horizon. Already quantified A/M lots for the same fund/product/delivery month are deducted first. U counts in `ALL-IN NEED` but remains on its expiry deadline rather than a guessed daily execution date.

The user-supplied Aberdeen UUID `1dca68d6-dc78-414d-ba87-4a7089e6a1dc` redirects to a hard 404 as of this check. It is not mapped to a fund or methodology without a corrected official URL, filename, or ticker.
