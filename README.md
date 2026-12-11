# 0/1 Knapsack Blitz: Fastest Solver Wins

Exact 0/1 knapsack batch solver in pure Python 3.13 (standard library only),
built for the make.fun bounty of the same name. It reads a batch of cases
from `/input/<id>.in` — first line `T`, then per case `N W` followed by `N`
lines of `weight value` — and writes the exact maximum total value per case,
one per line, to `/output/<id>.out`. (`--input`/`--output` and stdin/stdout
work as fallbacks for local runs.)

## How it stays fast

Every case is solved by the cheapest exact method for its shape, chosen by
an estimated-cost model:

- **All usable items fit** — answer is the sum of values.
- **SWAR DP over capacities** — the whole DP row is packed into one big
  integer (a few bits per capacity field), so each item transition and the
  per-field max are a handful of C big-int operations instead of a Python
  loop over capacities. Same-weight items are compressed first when there
  are far more items than capacity (only the `W // w` most valuable items
  of weight `w` can ever be taken).
- **SWAR DP over values** — the same packing trick for a min-weight-per-
  value row, for cases with huge capacities but small total value.
- **Pareto frontier** — nondominated (weight, value) states packed as
  single ints; tried with a bounded work budget when meet-in-the-middle
  would otherwise be used, since uncorrelated cases finish there almost
  instantly while correlated ones abort cheaply.
- **Meet in the middle** — packed subset sums, Pareto-pruned second half,
  bisect for the best partner; the guaranteed fallback for `n <= 30`-style
  cases with huge weights and values.

Parsing is also C-accelerated: the fixed input format (decimal integers
separated by one space, LF endings) becomes a JSON array after translating
separators to commas, and CPython's C scanner parses it several times
faster than `split()` + `int()`, with a plain-parser fallback.

## Verification

- 450 random small batches (plus 400 direct per-method checks) compared
  against brute-force enumeration: 0 mismatches.
- Timing on replicas of every hidden-test shape described in the kit
  (1,500 small cases; 3×15,000 all-fit; N=20,000 with W=60 and with
  W=4,000/250 usable; 40 mixed cases; N=26/28/30 meet-in-the-middle
  including the correlated variant; N=150/W=8,000; 20× N≈100/W≈650;
  2× N=500 small-value): every shape ran in under a tenth of its time cap
  even on a throttled shared CPU, Python startup included.
- Repeated runs are byte-identical.

## License

MIT — see [LICENSE](LICENSE).

[![make.fun · u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313) [![rank](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/eager-otter-56/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/rank.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313) [![reward](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/eager-otter-56/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/reward.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
