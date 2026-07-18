"""
test_difficulty.py -- correctness checks for the retarget algorithms.

Run with either:
    python test_difficulty.py
    python -m unittest test_difficulty

Uses only the standard library (unittest); no pytest required.
"""

import random
import unittest

from retarget import WORK_PER_DIFF, BitcoinRetarget, EMARetarget, LWMARetarget
from simulate import (piecewise_hashrate, simulate, blocks_to_recover,
                      expected_solvetime)

TARGET = 600


def make_algos():
    return [BitcoinRetarget(TARGET, epoch=2016),
            EMARetarget(TARGET, N=50),
            LWMARetarget(TARGET, N=90)]


class TestUnitAlgorithms(unittest.TestCase):
    """Direct unit tests of the algorithm math (no simulation)."""

    def test_lwma_returns_avg_when_on_target(self):
        # Constant difficulty D and every solvetime exactly T -> next_D == D.
        N, D = 90, 500.0
        diffs = [D] * (N + 2)
        ts = [i * TARGET for i in range(N + 2)]  # every interval == TARGET
        lw = LWMARetarget(TARGET, N=N)
        got = lw.next_difficulty(N + 1, diffs, ts)
        self.assertAlmostEqual(got, D, places=6)

    def test_ema_returns_prev_when_on_target(self):
        ema = EMARetarget(TARGET, N=50)  # ema seeded at TARGET
        # height < 2 -> not enough history, difficulty unchanged
        self.assertAlmostEqual(ema.next_difficulty(1, [777.0], [0.0]), 777.0)
        # height 2: solvetime == TARGET keeps ema at TARGET -> difficulty unchanged
        got = ema.next_difficulty(2, [777.0, 777.0], [0.0, TARGET])
        self.assertAlmostEqual(got, 777.0, places=6)

    def test_bitcoin_clamp_up(self):
        # Ultra-fast epoch -> rise capped at exactly clamp (4x).
        epoch, D0 = 10, 100.0
        bt = BitcoinRetarget(TARGET, epoch=epoch, clamp=4)
        diffs = [D0] * epoch
        ts = [i * 1.0 for i in range(epoch)]   # 1s intervals, far below target
        got = bt.next_difficulty(epoch, diffs, ts)
        self.assertAlmostEqual(got, D0 * 4, places=6)

    def test_bitcoin_clamp_down(self):
        # Ultra-slow epoch -> fall capped at exactly 1/clamp (0.25x).
        epoch, D0 = 10, 100.0
        bt = BitcoinRetarget(TARGET, epoch=epoch, clamp=4)
        diffs = [D0] * epoch
        ts = [i * (TARGET * 1000) for i in range(epoch)]  # huge intervals
        got = bt.next_difficulty(epoch, diffs, ts)
        self.assertAlmostEqual(got, D0 / 4, places=6)

    def test_bitcoin_frozen_between_epochs(self):
        bt = BitcoinRetarget(TARGET, epoch=2016)
        diffs = [123.0] * 100
        ts = [i * 10.0 for i in range(100)]
        for h in range(1, 100):
            self.assertEqual(bt.next_difficulty(h, diffs, ts), 123.0)


class TestSimulationProperties(unittest.TestCase):
    """End-to-end properties on the deterministic simulator."""

    def test_positive_and_monotonic(self):
        hr = piecewise_hashrate([(1, 1.0), (2000, 4.0), (5000, 0.5)])
        for algo in make_algos():
            d, ts, st = simulate(algo, hr, 6000, TARGET,
                                 initial_difficulty=TARGET)
            self.assertTrue(all(x > 0 for x in d[1:]), algo.name)
            self.assertTrue(all(st[i] > 0 for i in range(1, len(st))), algo.name)
            self.assertTrue(all(ts[i] > ts[i - 1] for i in range(1, len(ts))),
                            algo.name)

    def test_converges_to_target_constant_hashrate(self):
        # Constant hashrate: long-run block time must sit at the target.
        hr = piecewise_hashrate([(1, 1.0)])
        for algo in make_algos():
            _, _, st = simulate(algo, hr, 8064, TARGET,
                                initial_difficulty=TARGET)
            tail = st[4033:]                      # after warmup / two epochs
            mean = sum(tail) / len(tail)
            self.assertAlmostEqual(mean, TARGET, delta=0.02 * TARGET,
                                   msg="%s mean=%.2f" % (algo.name, mean))

    def test_difficulty_scales_with_hashrate(self):
        # Equilibrium difficulty is proportional to hashrate (D_eq = H*T/2^32).
        # Double the hashrate at block 4033 and confirm end difficulty ~doubles
        # for the responsive algorithms.
        hr = piecewise_hashrate([(1, 1.0), (4033, 2.0)])
        for algo in [EMARetarget(TARGET, N=50), LWMARetarget(TARGET, N=90)]:
            d, _, _ = simulate(algo, hr, 8064, TARGET, initial_difficulty=TARGET)
            base = sum(d[3000:4032]) / len(d[3000:4032])
            hi = sum(d[7000:8064]) / len(d[7000:8064])
            self.assertAlmostEqual(hi / base, 2.0, delta=0.05,
                                   msg="%s ratio=%.3f" % (algo.name, hi / base))
            # sanity: absolute equilibrium value D_eq = m * T
            self.assertAlmostEqual(hi, 2.0 * TARGET, delta=0.05 * 2.0 * TARGET)

    def test_responsive_faster_than_bitcoin(self):
        # After a step change, EMA and LWMA recover far sooner than Bitcoin.
        hr = piecewise_hashrate([(1, 1.0), (4033, 4.0)])
        rec = {}
        for algo in make_algos():
            _, _, st = simulate(algo, hr, 10080, TARGET, initial_difficulty=TARGET)
            rec[algo.name] = blocks_to_recover(st, 4033, TARGET)
        btc = rec["Bitcoin-2016"]
        self.assertIsNotNone(btc)
        for fast in ("EMA-50", "LWMA-90"):
            self.assertIsNotNone(rec[fast])
            self.assertLess(rec[fast], btc,
                            "%s (%s) not faster than Bitcoin (%s)"
                            % (fast, rec[fast], btc))
            # responsive algos should recover inside a few hundred blocks
            self.assertLess(rec[fast], 600, fast)

    def test_bitcoin_clamp_slows_crash_recovery(self):
        # An 8x hashrate crash cannot be undone in one epoch because of the 4x
        # clamp: difficulty can only fall 4x per retarget.
        hr = piecewise_hashrate([(1, 4.0), (2, 0.5)])  # instant 8x drop
        bt = BitcoinRetarget(TARGET, epoch=2016)
        d, _, _ = simulate(bt, hr, 4032, TARGET, initial_difficulty=4.0 * TARGET)
        # After the first retarget difficulty is clamped, still 2x equilibrium.
        after_first = d[2016]
        self.assertAlmostEqual(after_first / d[2015], 0.25, delta=1e-6)


class TestStochastic(unittest.TestCase):
    """Realistic Poisson-solvetime mode still holds the target on average."""

    def test_lwma_holds_target_stochastic(self):
        hr = piecewise_hashrate([(1, 1.0)])
        rng = random.Random(2024)
        _, _, st = simulate(LWMARetarget(TARGET, N=90), hr, 12000, TARGET,
                            initial_difficulty=TARGET, stochastic=True, rng=rng)
        tail = st[2000:]
        mean = sum(tail) / len(tail)
        # Large sample -> mean block time within 5% of target.
        self.assertAlmostEqual(mean, TARGET, delta=0.05 * TARGET,
                               msg="mean=%.2f" % mean)

    def test_expected_solvetime_formula(self):
        # solvetime = D * 2^32 / H ; with H = m*2^32 this is D/m.
        self.assertAlmostEqual(expected_solvetime(600.0, 2.0 * WORK_PER_DIFF),
                               300.0, places=6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
