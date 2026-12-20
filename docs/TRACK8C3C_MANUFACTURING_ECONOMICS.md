# Track 8C.3C manufacturing economics

Gross manufacturing savings are `baseline duration - selected duration` for comparable feasible configurations.

Net elapsed benefit subtracts incremental preparation expense, including evaluation cost and algorithm overhead.

Repeated production uses a synthetic H2D plate approximation: objects per plate from footprint, plate count from quantity, and reusable preparation. These are simulation estimates, not measured print times.

A one-off search that spends more preparation time than it saves has negative net benefit even when gross savings are positive. Track 6C and Hybrid both show negative mean net benefit on the confirmation campaign because their preparation cost is not recovered by manufacturing savings at quantity 1 accounting used in the single-build metric. Repeated-quantity accounting is reported separately in the quantity campaign.
