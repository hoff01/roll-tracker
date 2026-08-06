# Public Roll Sources and Coverage

Checked 2026-08-06. Source URLs are official provider, index-owner, or SEC locations. The production universe contains 26 passive or rules-based/index-linked vehicles. Discretionary active strategies and inactive products remain outside the certified core; the full inclusion/exclusion audit is in `FUND_UNIVERSE_AUDIT.md`.

## Automatically refreshed or calculated

| Source | Data used | Update mode |
| --- | --- | --- |
| USCF official holdings API | Dated contract, quantity/lots, market value, and portfolio weight for USO, BNO, USL, UGA, UNG, UNL, and USCI | Refreshed and normalized each connected run; the public site token is read in memory and never stored |
| USCF official annual roll CSV | Provider-announced roll windows, including UNG/UNL dates and USCI's fund-level window | Refreshed and normalized each connected run |
| ProShares official fund pages | Dated futures and index-swap holdings for UCO and SCO | Read from the public holdings table each connected run |
| Invesco official holdings service | Dated futures, weights, book values, expiries, and quantities for DBO, DBE, and DBC | Refreshed and normalized each connected run |
| iShares official product pages and holdings CSVs | Dated AUM; GSG and CMDY index-future overlays; COMT's direct futures book | Refreshed each connected run; overlay quantities are never allocated to commodity components, and COMT daily lots remain unprojected until a destination change is confirmed |
| KraneShares KMLM product page and holdings CSV | Dated signed WTI, ULSD, RBOB, and natural-gas lots and notional | Discovers the current dated official CSV on each connected run; future roll dates and destinations remain observed-dynamic |
| Direxion COM holdings CSV | Dated long/flat WTI, ULSD, RBOB, and natural-gas lots, reported notional, and holdings percent | Pulls the stable official CSV each connected run; absent flat markets are not fabricated and dynamic future dates remain blank |
| abrdn official daily-holdings service | Dated contract ticker, weight, market value, lots, and fund AUM for BCI and BCD | Request parameters are derived from each official fund page, then the official JSON response is normalized |
| Amundi official monthly LYTR factsheet | Current BEMEWTR benchmark energy weights and fund AUM | The updater tries recent official month ends and parses the newest available PDF; synthetic replication is kept explicit |
| WisdomTree official product pages and factsheets | CRUD, HEAT, UGAS, AIGE, AIGO, and BRNT benchmark exposure, vehicle structure, and dated AUM | Factsheets refresh each connected run; product-page AUM/components refresh when raw HTTP is available, otherwise the dated last-verified official snapshot is explicit; direct futures lots are `N/A` because the vehicles use synthetic replication |
| S&P GSCI methodologies and 2026 weights | Fifth-ninth business-day windows, designated contracts, and six energy-component targets | Calculated each run; official PDF retrieval attempted |
| Bloomberg Commodity Index methodology | BCOM and BCOM 3 Month Forward sixth-tenth-business-day windows, contract calendars, and 2026 targets | Calculated each run; official PDF fetched and hashed when reachable |
| Bloomberg Multi-Tenor methodology | CRUD's three equal WTI sleeves and explicit table/example roll days 5-9 | Calculated each run; the document's conflicting sixth-tenth prose is retained as a warning, not silently resolved |
| Bloomberg Energy and Metals Equal-Weighted methodology | Four equal-weighted energy components and a 25%-per-day roll on the first four business days | Calculated each run; official PDF fetched and hashed when reachable |
| Bloomberg Balanced WTI disclosures | Second-third-business-day monthly, June, and December sleeves for UCO/SCO | Calculated each run; current official holdings identify implementation |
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
- Current Invesco/DBIQ filing: <https://www.sec.gov/Archives/edgar/data/1328237/000119312526083563/dbc-20251231.htm>
- GSG: <https://www.ishares.com/us/products/239757/ishares-sp-gsci-commodityindexed-trust-fund>
- COMT: <https://www.ishares.com/us/products/270319/ishares-commodity-etf>
- CMDY: <https://www.ishares.com/us/products/292741/ishares-bloomberg-roll-select-commodity-strategy-etf-f_4>
- KMLM: <https://kraneshares.com/etf/kmlm/>
- KMLM summary prospectus: <https://kraneshares.com/resources/compliance/2026_08_01_kmlm_summary.prospectus.pdf>
- COM: <https://www.direxion.com/product/auspice-broad-commodity-strategy-etf>
- COM holdings CSV: <https://www.direxion.com/holdings/COM.csv>
- COM methodology: <https://www.direxion.com/uploads/COM-Methodology.pdf>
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
- Bloomberg Multi-Tenor methodology: <https://assets.bbhub.io/professional/sites/27/Bloomberg-Multi-Tenor-Index-Methodology1.pdf>
- Bloomberg Energy and Metals Equal-Weighted methodology: <https://data.bloomberglp.com/professional/sites/10/Bloomberg-Energy-and-Metals-EW-Index-Methodology-Document.pdf>
- LME trading calendar 2025-2035: <https://www.lme.com/-/media/files/trading/lme-trading-calendar-2025-2035.pdf>
- BEMEWTR index page: <https://www.bloomberg.com/professional/products/indices/quote/BEMEWTR:IND>

S&P may return HTTP 403 to a generic Python request even though the document is public in a browser. Such a response is recorded as `unavailable_using_bundled_verified_config`; it does not silently become a successful refresh.

## Fund universe

- USCF: USO, BNO, USL, UGA, UNG, UNL, USCI
- ProShares: UCO, SCO
- Invesco: DBO, DBE, DBC
- iShares: GSG, COMT, CMDY
- KraneShares: KMLM
- Direxion: COM
- abrdn: BCI, BCD
- WisdomTree: CRUD, HEAT, UGAS, AIGE, AIGO, BRNT
- Amundi: LYTR

Every configured vehicle has an automatic official source. A temporary provider outage remains explicit in `public_source_status.json`; it never causes the program to fabricate a position. Invesco, KraneShares, and Direxion may reuse only a dated official local snapshot no more than seven calendar days old, labeled `reused_recent_official_cache` with the original live error and cache path.

## Evidence rules

1. `observed_holdings` requires a dated official portfolio file.
2. `observed_holdings_reported_notional` identifies a direct official book whose provider labels futures value as notional rather than accounting market value.
3. `observed_from_holdings` means timing and destination are detected from successive dated files; it is not a projected roll schedule.
4. `observed_index_future_overlay` identifies GSG's or CMDY's actual index-future holding; overlay quantities are never allocated across underlying commodities.
5. `benchmark_component_weight_synthetic_replication` identifies WisdomTree or LYTR benchmark exposure; direct vehicle futures quantities and book values are shown as not applicable.
6. `provider_announced` requires an exact official schedule.
7. `official_annual_target_weight` and `official_methodology_target_weight` describe index targets, not linked-fund holdings.
8. `projected_methodology` is a calculated window, not proof of trading.
9. Dynamic or optimum-yield destination selection stays unknown until a current official file identifies it.
10. Provider-reported current lots and book values/notional remain distinct from calculated indicative roll lots or per-day figures.
11. Automatically normalized provider data stays in the timestamped local run; raw Bloomberg data is not committed.
12. The today-plus-next-five matrix covers petroleum and natural gas but emits daily numbers only for confirmed effective outgoing paths. Dynamic unconfirmed paths show `TBD`; index-overlay and synthetic quantities show `N/A`; unchanged designated contracts are omitted from the active-roll table.
