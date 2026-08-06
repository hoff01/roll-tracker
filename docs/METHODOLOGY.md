# Methodology

## Public roll intelligence

Before the open-interest pages are rendered, the pipeline validates the 26-vehicle passive/rules-based index-linked catalog, refreshes every official source, imports the USCF annual roll schedule, loads current official index targets, and calculates the next six months of methodology windows. The opening page and email first show the requested as-of date as **TODAY**, followed by the next five projected trading days, then the windows intersecting the next 31 calendar days.

Standard S&P GSCI uses the fifth through ninth S&P GSCI business days, which the official commodity-index policy defines by the NYSE holiday schedule, plus the current public designated-contract table. That table is stored by publication year: after its supported boundary, the report keeps only the projected roll dates and leaves unsupported contract pairs blank until the next annual table is configured. S&P GSCI Dynamic Roll also uses its NYSE-based calculation calendar. BCOM and its Brent, heating-oil, gasoline, energy, petroleum, and three-month-forward variants use the sixth through tenth BCOM business days; the forward version shifts to the contract that would be lead or next three calendar months later. Bloomberg WTI Multi-Tenor resets three WTI sleeves equally. Its public Table 1 and worked example say business days 5-9, while nearby prose says sixth-through-tenth; the implementation follows the explicit table/example and preserves the discrepancy in warnings. Bloomberg Energy and Metals Equal-Weighted rolls 25% on each of the first four days when both NYMEX and LME are open, follows its standing contract table across year boundaries, and resets its 12 components to equal weights quarterly. The implementation intersects maintained CME energy and London full-day session calendars, with the official LME 2025-2035 trading calendar controlling. Bloomberg Balanced WTI uses the second and third applicable business days. Benchmark-defined BCOM and DBIQ calendars remain explicitly projected where a public rule cannot be reduced to one exchange calendar; official provider calendars and disruption notices control.

The today-plus-five matrix includes WTI, Brent, NY Harbor ULSD/heating oil, low-sulfur gasoil, RBOB gasoline, and natural gas. A number is emitted only when an effective roll has a confirmed outgoing contract, a confirmed destination, and a dated official direct quantity. A pre-roll book is multiplied by the published daily step. An in-progress book is allocated across the remaining published steps or, for a confirmed provider contract path without daily percentages, across the remaining listed sessions. `TBD` means the contract change or destination is unconfirmed. `N/A` means the vehicle has no direct component lots or does not disclose them. For a direct book, zero means the methodology calculation window has no effective contract change; a synthetic no-change window remains `N/A` and is labeled as zero effective benchmark roll.

The detailed appendix uses this evidence order:

1. dated official direct fund holdings or index-future overlays;
2. current benchmark component weights for a synthetic vehicle;
3. official annual index targets for a linked index vehicle;
4. public benchmark sleeve weights; or
5. an explicit unavailable status.

An index target is never substituted for a fund's observed portfolio. GSG's observed `BB` S&P GSCI Excess Return index future is not mislabeled as direct commodity lots; fifth-through-ninth-day component rows are explicitly S&P GSCI benchmark look-through, while GSG's own index-future roll is sponsor-determined and observed through dated holdings. COMT's fifth-through-ninth-day dynamic calculation window does not create a lot projection until dated holdings confirm an effective contract change and selected destination; the current contract may remain unchanged. KMLM's signed direct book and COM's long/flat direct book are reported from dated official files, but neither receives an invented future roll date or destination; changes are observed from successive files. BRNT's `4W` label refers to the four-week Treasury-bill return in its total-return wrapper, not a four-week futures roll. BRNT and LYTR benchmark weights are not mislabeled as direct vehicle futures holdings. A methodology date is never labeled as provider-announced execution. USCF's published dates remain labeled projected/provider-announced and subject to change, exactly as the provider states.

For a USCF fund with an announced window, the report maps an outgoing/incoming contract path only when the latest official holdings and benchmark cadence support both sides. It reports the provider's exact current quantity and market value. Indicative total roll lots equal the absolute latest quantity in a confirmed mapped outgoing contract. If the roll is already in progress, the figure is labeled `remaining`; an approximate per-day figure divides that remaining book by the remaining listed U.S. energy business sessions. USL and UNL are twelve-contract ladders, so only the lead contract is mapped to the same delivery month twelve months forward. A broad fund-level window with no confirmed destination remains `TBD`. These calculated figures are never labeled as announced orders.

## Contract selection

For each configured product, the pipeline:

1. Requests the current chain from the first working generic ticker.
2. Generates dated monthly ticker candidates across the historical window so expired roll episodes can be recovered.
3. Requests delivery-month identity, security identity, and expiry candidates for each dated security.
4. Selects the first available true trading-expiry field from `FUT_LAST_TRADE_DT` and `LAST_TRADEABLE_DT`. A last-delivery date is never substituted for expiry.
5. Deduplicates aliases and sorts individual contracts by exact expiry.
6. Defines each episode as one dated front contract paired with the next dated contract, rejecting gaps that indicate a missing delivery month.

Continuous generics normally support discovery only. Gulf Coast Up-Down and Gulf Coast Jet Up-Down are explicit-pair exceptions. Their current observations and the prior six completed monthly roll windows are pulled from `UDS1`/`UDS2` and `WU1`/`WU2`. Every generic observation is mapped to the dated front/second contract pair active on that date so chart labels and expiry alignment remain contract-specific.

## Daily calculations

Only dates with common observations for both contracts are used.

```text
nearby_total = front_oi + deferred_oi
front_share = 100 * front_oi / nearby_total
deferred_share = 100 * deferred_oi / nearby_total
```

`deferred_share` is labeled percent complete. Front and deferred shares sum to 100%, subject only to displayed rounding.

For standard outright products, deferred OI must be positive. Front OI must be positive before expiry; a zero front balance is permitted only on day 0. This removes stale or missing zero records that would otherwise create artificial 0% or 100% historical paths.

For products using `fixed_front_building_deferred`, a legitimate zero deferred balance is retained as long as total OI is positive. Front OI is not required or expected to decline. A stable front balance with growing deferred OI is the intended pattern, and percent complete rises because the deferred side increases against the fixed front position.

## Expiry alignment

`days_to_expiry` counts Monday-Friday sessions in the half-open interval from the observation date through the day before the exact front last-trade date. The expiry date itself is day 0.

This alignment is product- and contract-specific. Exchange holidays are not filled with synthetic OI. If no observation exists on a session, that x-axis point remains absent.

An episode cannot begin before the preceding contract's last-trade date. This prevents the next pair from entering the report while it was still the second and third contract rather than the active front/deferred pair.

## Historical reference

Standard futures pages compare the current episode with eight prior completed instances of the same front/deferred contract-month pair. Month codes, not generic nearby positions, define that cohort. For example, `HOU6/HOV6` is compared only with prior `HOU/HOV` rolls.

The two Gulf Coast swap pages do not use annual same-month seasonality. Due to thinness in historical swap open-interest data, each page uses the six immediately preceding completed monthly front/second-month roll episodes. Those six episodes are consecutive monthly windows supplied by the configured generic pair; older months are not used as seasonal backfills.

A completed historical episode must have enough distinct observations, include an early roll-window observation, and reach the final five trading days. Standard products receive a conservative whole-episode check that can remove at most one path when it uniquely dominates the outer envelope by a large margin on many comparable days; an older valid instance of the same month pair is then used as a backfill when available.

The dominant-envelope exclusion is disabled for `fixed_front_building_deferred` products. A legitimate up-down history can remain near 100% front share early in the window because the front position is fixed and the deferred position has not yet built. Coverage requirements still apply, all six recent monthly windows are required, and the current roll is never screened or altered.

At each integer trading-day offset, the report calculates from the selected episodes:

- actual minimum
- Type-7 25th percentile
- arithmetic average
- Type-7 75th percentile
- actual maximum
- contributing episode count

The outer band remains a true min/max band. No interpolation, winsorization, or percentile relabeling is used. Selected, excluded, and backfilled contract pairs are recorded in `manifest.json`; recent-roll swap histories do not backfill with older seasonal months.

## Product report page

Each portrait product page uses four equal panels:

| Position | Metric | Interpretation |
| --- | --- | --- |
| Summary strip | Percent complete, trade date, expiry, and both OI values | Current status and one-session changes |
| Top left | Specific front-contract OI share | Front share of combined nearby OI |
| Top right | Specific deferred-contract OI share | Percent complete |
| Bottom left | Specific front-contract actual OI | Raw open contracts in the front contract |
| Bottom right | Specific deferred-contract actual OI | Raw open contracts in the next contract |

The light band is historical min/max, the darker band is the interquartile range, the dashed curve is the historical average, the yellow curve is the current episode, and the purple point is the latest common observation. Every visible label uses the dated contract, such as `QSQ6` or `UDSQ6`.

On the two Gulf Coast up-down pages, the bottom-left current line is expected to be flat or nearly flat while the bottom-right line builds. The upper-left share can still fall because its denominator increases, even though the underlying front OI does not decline.

## Freshness and delivery gates

The displayed trade date is the latest date on which both selected contracts have OI. Before Outlook is invoked, the default policy requires:

- no product more than two Monday-Friday business days behind the requested as-of date;
- no more than one business day between the oldest and newest product dates;
- exactly one readable portrait PDF with the opening roll summary, every product page, and the complete fund appendix; and
- one readable, high-resolution portrait PNG per product in configured order.

The PDF and inline email images are generated from the same figure objects. Validation results and file hashes are recorded in `manifest.json` before delivery begins.
