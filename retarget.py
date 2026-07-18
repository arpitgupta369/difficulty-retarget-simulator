"""
retarget.py -- difficulty adjustment algorithms for a proof-of-work chain.

Three retargeters share one interface:

    next_difficulty(height, difficulties, timestamps) -> float

where `difficulties[i]` is the difficulty used to mine block i and
`timestamps[i]` is that block's arrival time in seconds.  History is available
for indices 0..height-1; the method returns the difficulty for block `height`.

DIFFICULTY MODEL
----------------
Difficulty here is a plain positive real.  For a miner with hashrate H
(hashes/second) the expected time to find a block is

    solvetime = difficulty * WORK_PER_DIFF / H          (a Poisson process)

so at a fixed hashrate H the *equilibrium* difficulty that produces the target
solvetime T is

    D_eq = H * T / WORK_PER_DIFF.

Every algorithm below is a controller that steers difficulty toward that moving
equilibrium as the hashrate changes.  This is an EDUCATIONAL reference
implementation -- see the README disclaimer.  Randomness for the *simulation*
is generated elsewhere (simulate.py); nothing here needs cryptographic secrets.
"""

WORK_PER_DIFF = 2 ** 32  # ~hashes to solve a difficulty-1 block (Bitcoin uses 2**32)


class BitcoinRetarget:
    """Bitcoin's epoch retarget: adjust once every `epoch` blocks (2016).

        new_difficulty = old_difficulty * target_timespan / actual_timespan

    with actual_timespan clamped to [target_timespan/clamp, target_timespan*clamp]
    (Bitcoin uses clamp = 4).  Between epoch boundaries the difficulty is frozen.

    Historical note reproduced on purpose: the timespan of a 2016-block epoch
    spans only 2015 inter-block intervals, yet the reference client divides by
    2016 * T.  We keep Bitcoin's real (very slightly biased) behaviour and
    document it rather than silently "fixing" the off-by-one.
    """

    def __init__(self, target_time, epoch=2016, clamp=4):
        self.name = "Bitcoin-%d" % epoch
        self.target_time = float(target_time)
        self.epoch = epoch
        self.clamp = clamp

    def next_difficulty(self, height, difficulties, timestamps):
        prev = difficulties[height - 1]
        # Difficulty only changes on an epoch boundary.
        if height % self.epoch != 0:
            return prev
        target_span = self.epoch * self.target_time
        # Timespan of the just-completed epoch: last block time minus first.
        actual = timestamps[height - 1] - timestamps[height - self.epoch]
        lo, hi = target_span / self.clamp, target_span * self.clamp
        actual = min(max(actual, lo), hi)          # limit adjustment to +/- clamp x
        return prev * target_span / actual


class EMARetarget:
    """Per-block EMA controller (a simple altcoin-style algorithm).

    Keeps an exponential moving average of recent solvetimes and each block sets

        next_difficulty = prev_difficulty * target_time / ema_solvetime.

    The averaging window N (alpha = 1/N) is tiny compared with Bitcoin's 2016,
    so it reacts within tens of blocks instead of two weeks.
    """

    def __init__(self, target_time, N=50, clamp_mult=6):
        self.name = "EMA-%d" % N
        self.target_time = float(target_time)
        self.alpha = 1.0 / N
        self.clamp_mult = clamp_mult
        self.ema = float(target_time)   # seed the average at the target solvetime

    def next_difficulty(self, height, difficulties, timestamps):
        prev = difficulties[height - 1]
        if height < 2:
            return prev
        st = timestamps[height - 1] - timestamps[height - 2]   # latest solvetime
        # Clamp outliers so a single freak interval cannot swing difficulty wildly.
        st = min(max(st, 1e-9), self.clamp_mult * self.target_time)
        self.ema += (st - self.ema) * self.alpha
        return prev * self.target_time / self.ema


class LWMARetarget:
    """Linearly-Weighted Moving Average (Zawy's LWMA) -- an altcoin standard.

    More recent solvetimes get more weight (weight i for the i-th oldest block in
    the window of N).  With sum_D the total window difficulty and

        L = sum_{i=1..N} i * solvetime_i      (the weights sum to N(N+1)/2)

    the next difficulty is

        next_D = avg_D * T * N(N+1)/2 / L = sum_D * T * (N+1) / (2 * L),

    which is just  next_D = avg_D * T / weighted_avg_solvetime.  When every
    solvetime equals the target T this returns the average difficulty unchanged.
    """

    def __init__(self, target_time, N=90, clamp_mult=6):
        self.name = "LWMA-%d" % N
        self.target_time = float(target_time)
        self.N = N
        self.clamp_mult = clamp_mult

    def next_difficulty(self, height, difficulties, timestamps):
        prev = difficulties[height - 1]
        N = self.N
        if height <= N:
            return prev                # need N solvetimes of history first
        L = 0.0
        sum_D = 0.0
        cap = self.clamp_mult * self.target_time
        for i in range(1, N + 1):
            b = height - N - 1 + i     # b runs from height-N .. height-1
            st = timestamps[b] - timestamps[b - 1]
            st = min(max(st, 1e-9), cap)
            L += i * st
            sum_D += difficulties[b]
        if L <= 0:
            return prev
        return sum_D * self.target_time * (N + 1) / (2.0 * L)
