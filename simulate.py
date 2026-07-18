"""
simulate.py -- variable-hashrate difficulty simulator + demo.

Mines a chain block by block: each block's difficulty is chosen by a retarget
algorithm from the visible history, then the block's solvetime is drawn (Poisson
in --stochastic mode, or the exact expected value in the default deterministic
mode).  We then compare how Bitcoin's 2016-block retarget, an EMA controller and
an LWMA controller hold the block time near target as the hashrate jumps around.

NOTE ON RANDOMNESS: the only randomness here models block-discovery timing
(exponential solvetimes) and is seeded via random.Random for reproducibility.
This is a *simulation* knob, not key or nonce material, so the stdlib `random`
module is the right tool.  Anything security-sensitive would use `secrets` /
`os.urandom` instead -- there is nothing security-sensitive in this simulator.

Educational reference implementation -- see the README disclaimer.
"""

import argparse
import random

from retarget import WORK_PER_DIFF, BitcoinRetarget, EMARetarget, LWMARetarget


# --------------------------------------------------------------------------- #
# Core simulation
# --------------------------------------------------------------------------- #

def expected_solvetime(difficulty, hashrate):
    """Mean seconds to find a block: difficulty * WORK_PER_DIFF / hashrate."""
    return difficulty * WORK_PER_DIFF / hashrate


def piecewise_hashrate(segments):
    """Build a hashrate(height) function from (start_height, multiple) segments.

    `multiple` is expressed in units of WORK_PER_DIFF hashes/sec, so a multiple
    of m gives an equilibrium difficulty of exactly m * target_time (clean math:
    solvetime = difficulty / m).
    """
    segs = sorted(segments)

    def hashrate(height):
        mult = segs[0][1]
        for start, m in segs:
            if height >= start:
                mult = m
            else:
                break
        return mult * WORK_PER_DIFF

    return hashrate


def simulate(retargeter, hashrate_fn, num_blocks, target_time,
             initial_difficulty=1.0, stochastic=False, rng=None):
    """Mine `num_blocks` blocks. Returns (difficulties, timestamps, solvetimes),
    each a list indexed by block height with index 0 = genesis."""
    difficulties = [float(initial_difficulty)]
    timestamps = [0.0]
    solvetimes = [0.0]
    for h in range(1, num_blocks + 1):
        d = retargeter.next_difficulty(h, difficulties, timestamps)
        if d <= 0:                      # numeric guard; difficulty stays positive
            d = 1e-12
        difficulties.append(d)
        hashrate = hashrate_fn(h)
        mean_st = expected_solvetime(d, hashrate)
        if stochastic:
            st = rng.expovariate(1.0 / mean_st)     # Poisson block discovery
        else:
            st = mean_st                            # exact expectation
        timestamps.append(timestamps[-1] + st)
        solvetimes.append(st)
    return difficulties, timestamps, solvetimes


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #

def epoch_rows(solvetimes, difficulties, epoch, num_blocks):
    """Per-epoch (avg block time, end-of-epoch difficulty)."""
    rows = []
    h = 1
    e = 1
    while h <= num_blocks:
        end = min(h + epoch - 1, num_blocks)
        window = solvetimes[h:end + 1]
        avg_st = sum(window) / len(window)
        rows.append((e, h, end, avg_st, difficulties[end]))
        e += 1
        h = end + 1
    return rows


def blocks_to_recover(solvetimes, step_height, target, tol=0.10, window=100):
    """#blocks after a hashrate step until the trailing-`window` average block
    time returns within `tol` of target (None if it never does within the run)."""
    n = len(solvetimes) - 1
    for b in range(step_height + window, n + 1):
        seg = solvetimes[b - window + 1:b + 1]
        if abs(sum(seg) / len(seg) - target) <= tol * target:
            return b - step_height
    return None


def overall_stats(solvetimes, target, warmup):
    """(mean, stdev, pct within +/-10%) over blocks after `warmup`."""
    s = solvetimes[warmup + 1:]
    n = len(s)
    mean = sum(s) / n
    var = sum((x - mean) ** 2 for x in s) / n
    within = sum(1 for x in s if abs(x - target) <= 0.10 * target)
    return mean, var ** 0.5, 100.0 * within / n


RAMP = " .:-=+*#%@"   # ASCII intensity ramp (cp1252-safe), low -> high


def sparkline(values, lo, hi, width=60):
    """One-line ASCII bar of `values` bucketed into `width` columns, scaled to
    the shared [lo, hi] range so several sparklines are directly comparable."""
    n = len(values)
    span = (hi - lo) or 1.0
    out = []
    for c in range(width):
        a = c * n // width
        b = max(a + 1, (c + 1) * n // width)
        v = sum(values[a:b]) / (b - a)
        idx = int((v - lo) / span * (len(RAMP) - 1))
        out.append(RAMP[min(max(idx, 0), len(RAMP) - 1)])
    return "".join(out)


# --------------------------------------------------------------------------- #
# Demo
# --------------------------------------------------------------------------- #

def run_demo(target=600, num_blocks=14112, epoch=2016, seed=12345,
             stochastic=False):
    # Hashrate timeline: baseline, a 4x jump, then a crash to 0.5x. Step heights
    # sit just after epoch boundaries so Bitcoin's lag is easy to read.
    segments = [(1, 1.0), (4033, 4.0), (8065, 0.5)]
    hashrate_fn = piecewise_hashrate(segments)
    init_diff = segments[0][1] * target          # start at equilibrium

    algos = [BitcoinRetarget(target, epoch=epoch),
             EMARetarget(target, N=50),
             LWMARetarget(target, N=90)]

    results = {}
    for algo in algos:
        rng = random.Random(seed)   # same random stream for every algorithm
        results[algo.name] = simulate(algo, hashrate_fn, num_blocks, target,
                                       initial_difficulty=init_diff,
                                       stochastic=stochastic, rng=rng)
    names = [a.name for a in algos]

    mode = "stochastic (Poisson solvetimes)" if stochastic else "deterministic (exact expectation)"
    print("=" * 74)
    print("Difficulty Retarget Simulator")
    print("=" * 74)
    print("Target block time : %d s     Blocks : %d     Mode : %s"
          % (target, num_blocks, mode))
    print("Difficulty model  : solvetime = difficulty * 2^32 / hashrate")
    print()
    print("Hashrate timeline (x = multiple of baseline; equilibrium diff = x * target):")
    ends = [s[0] - 1 for s in segments[1:]] + [num_blocks]
    for (start, mult), end in zip(segments, ends):
        print("   blocks %6d - %-6d : %.1fx   (equilibrium difficulty %.0f)"
              % (start, end, mult, mult * target))
    print()

    # ---- per-epoch average block time -------------------------------------- #
    print("-" * 74)
    print("Average block time per %d-block epoch  (target = %d s)" % (epoch, target))
    print("-" * 74)
    header = "epoch  blocks           " + "".join("%14s" % n for n in names)
    print(header)
    rows_by = {n: epoch_rows(results[n][2], results[n][0], epoch, num_blocks) for n in names}
    for i in range(len(rows_by[names[0]])):
        e, lo, hi, _, _ = rows_by[names[0]][i]
        line = "%3d    %5d-%-6d   " % (e, lo, hi)
        line += "".join("%14.1f" % rows_by[n][i][3] for n in names)
        print(line)
    print()

    # ---- end-of-epoch difficulty vs equilibrium ---------------------------- #
    print("-" * 74)
    print("End-of-epoch difficulty  (equilibrium shown for reference)")
    print("-" * 74)
    print("epoch  blocks           %12s" % "equilibrium" + "".join("%14s" % n for n in names))
    for i in range(len(rows_by[names[0]])):
        e, lo, hi, _, _ = rows_by[names[0]][i]
        eq = hashrate_fn(hi) / WORK_PER_DIFF * target
        line = "%3d    %5d-%-6d   %12.0f" % (e, lo, hi, eq)
        line += "".join("%14.0f" % rows_by[n][i][4] for n in names)
        print(line)
    print()

    # ---- convergence after each hashrate step ------------------------------ #
    print("-" * 74)
    print("Recovery after each hashrate change")
    print("(blocks until the trailing 100-block avg block time is within 10% of target)")
    print("-" * 74)
    print("step at block  change        " + "".join("%14s" % n for n in names))
    for start, mult in segments[1:]:
        prev_mult = [m for s, m in segments if s < start][-1]
        line = "%13d  %.1fx -> %.1fx  " % (start, prev_mult, mult)
        for n in names:
            r = blocks_to_recover(results[n][2], start, target)
            line += "%14s" % (str(r) if r is not None else ">run")
        print(line)
    print()

    # ---- overall quality --------------------------------------------------- #
    print("-" * 74)
    print("Overall block-time quality (excluding first epoch warmup)")
    print("-" * 74)
    print("%-14s %12s %12s %14s" % ("algorithm", "mean (s)", "stdev (s)", "% on-target"))
    for n in names:
        mean, sd, pct = overall_stats(results[n][2], target, epoch)
        print("%-14s %12.1f %12.1f %13.1f%%" % (n, mean, sd, pct))
    print()

    # ---- difficulty response sparklines ------------------------------------ #
    print("-" * 74)
    print("Difficulty response over the run  (ramp '%s', shared scale)" % RAMP.strip())
    print("-" * 74)
    all_d = [results[n][0][1:] for n in names]
    lo = min(min(d) for d in all_d)
    hi = max(max(d) for d in all_d)
    eq_series = [hashrate_fn(h) / WORK_PER_DIFF * target for h in range(1, num_blocks + 1)]
    print("%-14s |%s|" % ("equilibrium", sparkline(eq_series, lo, hi)))
    for n, d in zip(names, all_d):
        print("%-14s |%s|" % (n, sparkline(d, lo, hi)))
    print()
    print("Takeaway: Bitcoin's 2016-block epoch reacts in a lagging staircase, so")
    print("blocks run fast after a hashrate jump and painfully slow after a crash")
    print("(the 4x clamp caps how quickly difficulty can fall).  The per-block EMA")
    print("and LWMA controllers track the moving equilibrium within tens of blocks.")
    print("=" * 74)


def main():
    p = argparse.ArgumentParser(description="Difficulty retarget simulator")
    p.add_argument("--demo", action="store_true",
                   help="run the built-in variable-hashrate comparison (default)")
    p.add_argument("--blocks", type=int, default=14112, help="blocks to simulate")
    p.add_argument("--target", type=int, default=600, help="target block time (s)")
    p.add_argument("--epoch", type=int, default=2016, help="Bitcoin retarget epoch")
    p.add_argument("--seed", type=int, default=12345, help="RNG seed (stochastic)")
    p.add_argument("--stochastic", action="store_true",
                   help="draw Poisson solvetimes instead of exact expectations")
    args = p.parse_args()
    # The demo is the default action.
    run_demo(target=args.target, num_blocks=args.blocks, epoch=args.epoch,
             seed=args.seed, stochastic=args.stochastic)


if __name__ == "__main__":
    main()
