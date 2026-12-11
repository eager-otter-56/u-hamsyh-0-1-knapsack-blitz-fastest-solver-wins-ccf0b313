"""Exact 0/1 knapsack batch solver (make.fun: Knapsack Blitz).

Reads a batch from /input/<id>.in (the only file in /input) and writes one
optimal value per case to /output/<id>.out.  --input/--output and stdin/stdout
are accepted as fallbacks for local runs.

Per case the cheapest exact method is picked by estimated cost:
  * every usable item fits      -> sum of values
  * SWAR DP over capacities     -> DP row packed into one big integer,
                                   transitions/max done by C big-int ops
  * SWAR DP over values         -> packed min-weight row, same trick
  * meet in the middle (n <= 30ish, packed subset sums)
  * Pareto frontier merge       -> tried first with a bounded work budget
                                   when MITM would otherwise be used
                                   (uncorrelated cases finish there fast),
                                   and as a safety net outside the bounds
"""

import os
import sys
from _bisect import bisect_right
from _json import make_scanner
from _operator import itemgetter

# --------------------------------------------------------------------------
# Fast integer parsing.  The input format is fixed (decimal integers separated
# by one space, LF line endings), so after translating separators to commas
# the whole file is a JSON array of integers and CPython's C scanner parses
# it several times faster than split()+int().  Any deviation falls back to
# the plain split parser.
# --------------------------------------------------------------------------

_TABLE = bytes.maketrans(b" \n", b",,")


class _ScanCtx:
    object_hook = None
    object_pairs_hook = None
    parse_int = int
    parse_float = float
    strict = True
    memo = {}

    @staticmethod
    def parse_constant(_s):
        return 0


_scan = make_scanner(_ScanCtx())


def parse_ints(data):
    try:
        if data[-1:] == b"\n":
            data = data[:-1]
        text = data.translate(_TABLE).decode("ascii")
        return _scan("".join(("[", text, "]")), 0)[0]
    except Exception:
        return list(map(int, data.split()))


# --------------------------------------------------------------------------
# SWAR helpers.  A DP row is packed into one big integer, B bits per field.
# Field values always stay below 2**(B-1) (top bit clear), which makes a
# branch-free per-field max/min possible:
#   d = (a | H) - b        H = top bit of every field; no borrow crosses a
#                          field boundary, and d's top bit is set exactly
#                          where a >= b
#   m = h - (h >> (B-1))  h = d & H; m = low B-1 bits all set where a >= b
#   max(a, b) = b ^ ((a ^ b) & m)
#   min(a, b) = a ^ ((a ^ b) & m)
# --------------------------------------------------------------------------

_cap_cache = {}


def _packed_params(fields, B):
    """(repunit R with 1 in every field, top-bit mask H, full mask)."""
    R = 1
    f = 1
    while f < fields:
        R |= R << (f * B)
        f *= 2
    full = (1 << (fields * B)) - 1
    R &= full
    return R, R << (B - 1), full


def dp_capacity(items, W, total_value):
    """dp[c] = best value with total weight <= c, packed B bits per c."""
    B = ((total_value.bit_length() + 4) // 4) * 4
    key = (W, B)
    params = _cap_cache.get(key)
    if params is None:
        params = _packed_params(W + 1, B)
        if len(_cap_cache) < 4096:
            _cap_cache[key] = params
    R, H, full = params
    s = B - 1
    dp = 0
    for w, v in items:
        # Adding v to every source field then shifting by w fields gives the
        # candidate row; fields below w stay 0 and lose the max, fields
        # above W are masked off.  dp field + v <= total_value < 2**(B-1),
        # so the addition never carries into the next field.
        cand = ((dp + v * R) << (w * B)) & full
        d = (dp | H) - cand
        h = d & H
        m = h - (h >> s)
        dp = cand ^ ((dp ^ cand) & m)
    return (dp >> (W * B)) & ((1 << B) - 1)


def dp_value(items, W, total_value):
    """dp[v] = minimum weight achieving value exactly v (INF = W+1 if not)."""
    INF = W + 1
    max_w = 0
    for w, _v in items:
        if w > max_w:
            max_w = w
    # Fields must hold INF + max_w without reaching the top bit.
    B = (((INF + max_w).bit_length() + 4) // 4) * 4
    fields = total_value + 1
    R, H, full = _packed_params(fields, B)
    s = B - 1
    inf_rep = INF * R
    dp = inf_rep - INF  # field 0 = 0, every other field = INF
    low_fill = {}
    for w, v in items:
        cand = ((dp + w * R) << (v * B)) & full
        # Fields below v are 0 after the shift; a min would wrongly pick
        # them, so fill them with INF (cached per distinct v).
        fill = low_fill.get(v)
        if fill is None:
            fill = inf_rep & ((1 << (v * B)) - 1)
            low_fill[v] = fill
        cand |= fill
        d = (dp | H) - cand
        h = d & H
        m = h - (h >> s)
        dp = dp ^ ((dp ^ cand) & m)
    # dp[v] <= W is not monotone in v (some values are unachievable), so
    # first turn dp into suffix minima: dp2[v] = min weight achieving any
    # value >= v, which is non-decreasing in v.  Doubling shifts do this in
    # log steps; fields shifted in from above the top are filled with INF.
    shift = 1
    while shift <= total_value:
        moved = dp >> (shift * B)
        keep = fields - shift
        if keep < fields:
            moved |= inf_rep & (full ^ ((1 << (keep * B)) - 1))
        d = (dp | H) - moved
        h = d & H
        m = h - (h >> s)
        dp = dp ^ ((dp ^ moved) & m)
        shift *= 2
    # Largest v whose suffix minimum fits.
    mask = (1 << B) - 1
    lo, hi = 0, total_value
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if ((dp >> (mid * B)) & mask) <= W:
            lo = mid
        else:
            hi = mid - 1
    return lo


def meet_in_middle(items, W, total_value):
    """Subset sums packed as (weight << VB) | value in single ints."""
    VB = total_value.bit_length() + 1
    vmask = (1 << VB) - 1
    # Heaviest first, dealt alternately into the two halves: balances the
    # halves and makes the capacity filter bite early during generation.
    ordered = sorted(items, reverse=True)
    halves = (ordered[0::2], ordered[1::2])

    def generate(part):
        lst = [0]
        processed_weight = 0
        for w, v in part:
            delta = (w << VB) | v
            limit = W - w
            if processed_weight <= limit:
                lst += [x + delta for x in lst]
            else:
                lst += [x + delta for x in lst if (x >> VB) <= limit]
            processed_weight += w
        return lst

    first = generate(halves[0])
    second = generate(halves[1])
    second.sort()
    # Pareto-prune the second half: weights ascending, values strictly
    # increasing, so a bisect finds the best partner for any remaining room.
    bw = []
    bv = []
    best = -1
    for x in second:
        v = x & vmask
        if v > best:
            best = v
            bw.append(x >> VB)
            bv.append(v)
    ans = 0
    for x in first:
        i = bisect_right(bw, W - (x >> VB)) - 1
        cand = (x & vmask) + bv[i]
        if cand > ans:
            ans = cand
    return ans


def pareto(items, W, total_value, budget=None):
    """Nondominated (weight, value) frontier, packed as single ints.

    For uncorrelated weights/values the frontier stays tiny and this beats
    every DP; for correlated ones it explodes.  With a work budget (total
    merged frontier elements) it returns None instead of finishing, so the
    caller can fall back to a DP/MITM with only bounded wasted work.
    """
    VB = total_value.bit_length() + 1
    vmask = (1 << VB) - 1
    frontier = [0]
    work = 0
    for w, v in items:
        delta = (w << VB) | v
        limit = W - w
        shifted = [x + delta for x in frontier if (x >> VB) <= limit]
        merged = sorted(frontier + shifted)
        work += len(merged)
        if budget is not None and work > budget:
            return None
        out = []
        best = -1
        for x in merged:
            val = x & vmask
            if val > best:
                best = val
                out.append(x)
        frontier = out
    return frontier[-1] & vmask


def _compress_by_weight(items, W):
    """Keep, per weight w, only the W//w most valuable items: no feasible
    set contains more copies of weight w than that."""
    buckets = [[] for _ in range(W + 1)]
    for w, v in items:
        buckets[w].append(v)
    out = []
    for w in range(1, W + 1):
        vals = buckets[w]
        if not vals:
            continue
        keep = W // w
        if len(vals) > keep:
            vals.sort(reverse=True)
            del vals[keep:]
        out += [(w, v) for v in vals]
    return out


def solve_case(items, W, total_value):
    """items: usable items only (weight <= W, value > 0), not all fitting."""
    n = len(items)
    if n == 1:
        return items[0][1]
    if n == 2:
        return max(items[0][1], items[1][1])

    # Estimated costs in comparable units (bit-transitions for the packed
    # DPs, a calibrated constant per enumerated subset for MITM).
    b_cap = ((total_value.bit_length() + 4) // 4) * 4
    cost_cap = n * (W + 1) * b_cap if W <= 200000 else None
    # Field width for the value DP is within a bit of this estimate.
    b_val = (((W + 1).bit_length() + 5) // 4) * 4
    cost_val = (
        n * (total_value + 1) * b_val * 13 // 10
        if total_value <= 2000000
        else None
    )
    cost_mitm = (1 << ((n + 1) // 2)) * 4000 if n <= 44 else None
    costs = [c for c in (cost_cap, cost_val, cost_mitm) if c is not None]

    # When meet-in-the-middle is the cheapest guaranteed method, first try
    # the Pareto frontier with a bounded work budget: uncorrelated cases
    # finish there orders of magnitude faster than enumerating subsets,
    # correlated ones abort cheaply.  (Against the packed DPs the frontier
    # does not win, so it is not tried there.)
    if cost_mitm is not None and costs and cost_mitm == min(costs):
        ans = pareto(items, W, total_value, budget=16000)
        if ans is not None:
            return ans

    if cost_cap is not None and cost_cap == min(costs):
        if n > 4 * (W + 1):
            items = _compress_by_weight(items, W)
        return dp_capacity(items, W, total_value)
    if cost_val is not None and cost_val == min(costs):
        return dp_value(items, W, total_value)
    if cost_mitm is not None:
        return meet_in_middle(items, W, total_value)
    return pareto(items, W, total_value)


def solve_batch(nums):
    answers = []
    if not nums:
        return answers
    t = nums[0]
    p = 1
    for _ in range(t):
        n = nums[p]
        W = nums[p + 1]
        p += 2
        if n == 0 or W == 0:
            p += 2 * n
            answers.append(0)
            continue
        weights = nums[p:p + 2 * n:2]
        values = nums[p + 1:p + 2 * n:2]
        p += 2 * n
        if sum(weights) <= W:
            # Everything fits (each weight <= total <= W); values are >= 0.
            answers.append(sum(values))
            continue
        items = [(w, v) for w, v in zip(weights, values) if w <= W and v]
        if not items:
            answers.append(0)
            continue
        total_w = sum(map(itemgetter(0), items))
        total_v = sum(map(itemgetter(1), items))
        if total_w <= W:
            answers.append(total_v)
        else:
            answers.append(solve_case(items, W, total_v))
    return answers


def main(argv):
    in_path = None
    out_path = None
    args = argv[1:]
    i = 0
    while i < len(args):
        if args[i] == "--input" and i + 1 < len(args):
            in_path = args[i + 1]
            i += 2
        elif args[i] == "--output" and i + 1 < len(args):
            out_path = args[i + 1]
            i += 2
        else:
            i += 1
    if in_path is None and os.path.isdir("/input"):
        names = sorted(os.listdir("/input"))
        if names:
            in_path = os.path.join("/input", names[0])
            if out_path is None:
                stem = names[0][:-3] if names[0].endswith(".in") else names[0]
                out_path = os.path.join("/output", stem + ".out")
    if in_path is not None:
        with open(in_path, "rb") as fh:
            data = fh.read()
    else:
        data = sys.stdin.buffer.read()
    answers = solve_batch(parse_ints(data))
    text = "".join("%d\n" % a for a in answers)
    if out_path is not None:
        out_dir = os.path.dirname(out_path)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(out_path, "w") as fh:
            fh.write(text)
        os.chmod(out_path, 0o644)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
