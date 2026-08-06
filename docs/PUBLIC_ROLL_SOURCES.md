# Public Roll Sources and Coverage

Checked 2026-08-05. Source URLs are official provider, index-owner, or SEC locations.

## Automatically refreshed or calculated

| Source | Data used | Update mode |
| --- | --- | --- |
| USCF official public holdings API | Dated contract, quantity/lots, market value, and portfolio weight for USO, BNO, USL, UGA, and USE | Refreshed and normalized each connected run; the public site token is read in memory and never stored |
| USCF official annual roll CSV | Provider-announced roll windows for USO, BNO, USL, and UGA | Refreshed and normalized each connected run |
| ProShares official fund pages | Dated futures and index-swap holdings for OILK, UCO, and SCO | Read from the public holdings table once per connected run; raw HTML is not retained |
| S&P GSCI methodology | Fifth-ninth business-day roll and 2026 designated energy contracts | Calculated each run; official PDF retrieval attempted |
| S&P GSCI 2026 weight announcement | Six energy-component RPDWs | Versioned configuration; official PDF retrieval attempted |
| Bloomberg Commodity Index methodology | Sixth-tenth business-day roll, energy contract calendar, and 2026 targets | Official PDF fetched and hashed when reachable |
| Bloomberg Balanced WTI methodology disclosed by UCO/SCO | Second-third business-day monthly, June, and December sleeves | Calculated each run |

Official links:

- S&P GSCI index and current documents: <https://www.spglobal.com/spdji/en/indices/commodities/sp-gsci/>
- S&P GSCI methodology: <https://www.spglobal.com/spdji/en/documents/methodologies/methodology-sp-gsci.pdf>
- S&P GSCI 2026 weights: <https://www.spglobal.com/spdji/en/documents/indexnews/announcements/20251106-1480756/1480756_spgsci2026cpwindexannouncement.pdf>
- Bloomberg Commodity Index methodology: <https://assets.bbhub.io/professional/sites/27/BCOM-Methodology-FEB-2026.pdf>
- ProShares UCO: <https://www.proshares.com/our-etfs/leveraged-and-inverse/UCO>
- ProShares SCO: <https://www.proshares.com/our-etfs/leveraged-and-inverse/SCO>
- USCF holdings: <https://www.uscfinvestments.com/holdings/uso>
- USCF roll resources: <https://www.uscfinvestments.com/resources/uso>

S&P may return HTTP 403 to a generic Python request even though the document is public in a browser. Such a response is recorded as `unavailable_using_bundled_verified_config`; it does not silently become a successful refresh.

## Official fund holdings and announced schedules

The catalog covers:

- USCF: USO, BNO, USL, UGA, USE
- ProShares: OILK, UCO, SCO
- Invesco: DBO, DBE, DBC, PDBC
- iShares: GSG
- abrdn: BCI

Official source pages are recorded in `public_roll/config/funds.json`. The updater uses the public USCF website API/CSV and the public ProShares holdings tables at report frequency. It does not retain raw provider responses, access disallowed API/product-data paths, bypass authentication, or redistribute provider files. The remaining providers require a current official download, filing, or selection report and therefore stay explicit rather than being inferred.

- USCF terms: <https://www.uscfinvestments.com/terms-of-use>
- ProShares terms: <https://www.proshares.com/legal/terms-and-conditions>
- Invesco terms: <https://www.invesco.com/us/en/resources/terms-of-use.html>
- DBIQ current selection reports: <https://index.db.com/dbiq-web/>
- GSG: <https://www.ishares.com/us/products/239757/ishares-sp-gsci-commodityindexed-trust-fund>
- BCI filings: <https://www.sec.gov/Archives/edgar/data/1597934/>

## Evidence rules

1. `observed_holdings` requires a dated official portfolio file.
2. `provider_announced` requires an exact official schedule.
3. `official_annual_target_weight` describes an index target, not a linked fund's reported position.
4. `projected_methodology` is a calculated window, not proof of trading.
5. Active or optimum-yield contract selection remains unknown until a current official file identifies it.
6. Automatically normalized provider data stays in the timestamped local run; raw responses and Bloomberg data are not committed.
7. `current book lots` and `book value` are provider-reported fields; `indicative roll lots` and any per-day figure are calculations from that latest outgoing book and are labeled as estimates.
