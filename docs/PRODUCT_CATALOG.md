# Product Catalog

All product names, contract identifiers, enablement, report order, and open-interest behavior are controlled in one file:

```text
config\products.toml
```

No Python, chart, PDF, or email file needs to be edited when a product is added or reordered. The first `report_order` list is the source of truth for product-page order, inline image order, filenames, freshness checks, product roll-pressure coverage, and manifest order. The all-product front-three summary always precedes these product pages.

## Change the PDF and email order

Edit only the first setting in `config\products.toml`:

```toml
report_order = [
  "heating_oil",
  "gasoil",
  "brent",
  "gulf_coast_up_down",
  "gulf_coast_jet_up_down",
  "rbob",
  "natural_gas",
  "wti",
]
```

The first key becomes PDF page 2 and the first product roll-inventory page embedded in Outlook; page 1 is the summary. The second key becomes product page 3, and so on. Removing a key from this list disables that product without deleting its definition. Adding it back re-enables it. Every enabled key must also appear in the generated `product_roll_pressure` artifact, even when it has no ETF/fund mapping.

## Standard contract example

Add the unique key to `report_order`, then add one matching block:

```toml
[products.natural_gas]
common_name = "Natural Gas"
generic_tickers = ["NG1 Comdty"]
contract_roots = ["NG"]
```

Natural gas is enabled in the default catalog. On the next run, the pipeline automatically discovers its dated contracts, pulls open-interest history, selects the first three unexpired contracts using their exact last-trade dates, adds the PDF page and email image, includes the product in all freshness and asset checks, and writes its exact front-three OI and matched fund-roll fields to `data\product_roll_pressure.json` and `.csv`.

## Add an explicit front/deferred pair

Use this structure when the live report must come directly from separate `1` and `2` generics:

```toml
[products.gulf_coast_up_down]
common_name = "Gulf Coast Up-Down"
generic_tickers = ["UDS1 Comdty"]
deferred_generic_tickers = ["UDS2 Comdty"]
contract_roots = ["UDS"]
open_interest_profile = "fixed_front_building_deferred"
history_selection = "recent_rolls"
history_data_source = "explicit_generic_pair"
history_episodes = 6
minimum_history_episodes = 6
demo_open_interest_scale = 16500
demo_expiry_rule = "same_month_end"
```

The production run resolves the dated front and second contracts, verifies any available generic expiry fields against the current pair, and maps the direct generic open-interest observations across the current window and six immediately preceding completed monthly roll windows. The six recent rolls replace same-month seasonality due to thinness in historical swap OI data.

## Product fields

| Field | Required | Purpose |
| --- | --- | --- |
| `common_name` | Yes | Exact human-readable heading used in the PDF and email. |
| `generic_tickers` | Yes | Front generic candidates, tried from left to right. |
| `deferred_generic_tickers` | No | Explicit second-nearby generics positionally paired with `generic_tickers`. |
| `contract_roots` | Yes | Individual-contract roots positionally paired with the front generics. |
| `open_interest_profile` | No | `standard_roll` or `fixed_front_building_deferred`; defaults to `standard_roll`. |
| `history_selection` | No | `same_month_pair` or `recent_rolls`; defaults to `same_month_pair`. |
| `history_data_source` | No | `dated_contracts` or `explicit_generic_pair`; defaults to `dated_contracts`. |
| `history_episodes` | No | Product-specific historical episode count; otherwise the global report value is used. |
| `minimum_history_episodes` | No | Minimum validated episode count; otherwise the smaller of the global minimum and product target is used. |
| `demo_open_interest_scale` | No | Approximate size of synthetic demo OI; defaults to `100000`. It never affects live data. |
| `demo_expiry_rule` | No | Synthetic-demo expiry shape; defaults to `previous_month_end`. It never overrides queried expiry dates. |

For a fallback family, keep the arrays aligned:

```toml
generic_tickers = ["QS1 Comdty", "GO1 Comdty"]
contract_roots = ["QS", "GO"]
```

For explicit pairs with fallbacks, all three arrays must have the same length. Each front generic is paired with the deferred generic and root at the same position.

## Open-interest profiles

`standard_roll` requires positive deferred OI and positive front OI before expiry. This avoids interpreting stale zero records as a real 100%/0% roll state.

`fixed_front_building_deferred` is intended for the Gulf Coast up-down contracts. It preserves a flat front balance, permits legitimate zero deferred OI, and expects roll completion to rise as the deferred contract builds. The historical whole-episode dominant-envelope filter is disabled for this profile so a valid early 100% front-share path is not discarded.

## Historical selection

`same_month_pair` selects prior years of the same delivery-month pair and is the default for standard futures. `recent_rolls` selects consecutive recent completed monthly roll windows without a seasonal match.

`dated_contracts` uses individual-contract OI for history. `explicit_generic_pair` uses the configured front and second generics for history and maps each observation back to its dated contract pair. It requires `deferred_generic_tickers`.

For the two Gulf Coast swap products, `recent_rolls`, `explicit_generic_pair`, and `history_episodes = 6` are used together. All six recent windows are required, and older seasonal months are not used as backfills.

## Optional demo expiry rules

- `previous_month_end`
- `same_month_end`
- `same_month_14_minus_2bd`
- `two_months_prior_end`
- `previous_month_25_minus_3bd`

These rules exist only to produce realistic unlicensed samples. A live run uses queried last-trade fields.

## Safety checks

The run stops before any data or Outlook work begins when:

- `report_order` is empty or contains duplicate keys;
- an ordered key has no matching product block;
- two enabled products have the same `common_name`;
- a generic ticker or contract root is blank or duplicated;
- front, deferred, and root arrays are not positionally paired;
- the same generic is reused as both front and deferred;
- a ticker does not end in ` Comdty`;
- `open_interest_profile` is unsupported; or
- a history mode/source is unsupported or generic history lacks a configured second generic;
- a product minimum history count exceeds its target; or
- optional demo values are invalid.

After editing the catalog, double-click `Check_Complete_Roll_Pull.bat`. It validates the file and prints the exact enabled order, both configured generics, contract roots, and the OI profile without contacting the data service or Outlook. Then use `Demo_Complete_Roll_Pull.bat` to create a synthetic draft with the same front-three summary and product/image order.
