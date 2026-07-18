# Difficulty Retarget Simulator

**Watch a proof-of-work chain fight to keep block time on target as the hashrate swings -- Bitcoin's two-week epoch retarget vs per-block EMA/LWMA controllers, side by side.**

## What this is

Every proof-of-work blockchain has a control loop that adjusts *mining difficulty*
so the average time between blocks stays near a target (10 minutes for Bitcoin,
often 1-2 minutes for altcoins), no matter how much hashrate joins or leaves the
network. This repo implements three real difficulty-adjustment algorithms and
runs them against the same variable-hashrate timeline so you can see, in numbers,
how tightly each one holds the target. It sits in the consensus/mining layer of a
blockchain: the retarget rule is a consensus-critical part of how nodes agree on
what a valid block is.

The three algorithms are Bitcoin's **2016-block epoch retarget**, a per-block
**EMA** (exponential moving average) controller, and a per-block **LWMA**
(linearly-weighted moving average, the widely-deployed Zawy algorithm used by
many altcoins). This is an educational reference, not a mining node.

## How it works

The chain is modelled as a Poisson block-discovery process. For a miner with
hashrate `H` and a block of difficulty `D`, the expected time to find that block is

```
solvetime = D * WORK_PER_DIFF / H          (WORK_PER_DIFF = 2^32, as in Bitcoin)
```

So at a fixed hashrate the *equilibrium* difficulty that yields the target
solvetime `T` is `D_eq = H * T / WORK_PER_DIFF`. Difficulty adjustment is just a
controller chasing that moving equilibrium. Each algorithm decides the next
block's difficulty from visible history:

- **Bitcoin (epoch retarget).** Every 2016 blocks:
  `new_D = old_D * target_timespan / actual_timespan`, where
  `target_timespan = 2016 * T` and `actual_timespan` is the wall-clock span of the
  epoch, **clamped to `[target_timespan/4, target_timespan*4]`** so difficulty can
  move at most 4x per retarget. Between boundaries the difficulty is frozen. (The
  simulator faithfully reproduces Bitcoin's historical off-by-one: a 2016-block
  epoch spans only 2015 intervals, yet the formula divides by `2016 * T`. It is
  documented in `retarget.py`, not silently "fixed".)

- **EMA (per block).** Keep an exponential moving average of recent solvetimes
  (`alpha = 1/N`) and set `next_D = prev_D * T / ema_solvetime` every block.

- **LWMA (per block).** Weight the last `N` solvetimes linearly (the most recent
  block counts most). With `L = sum_{i=1..N} i * solvetime_i` and `sum_D` the total
  window difficulty, `next_D = sum_D * T * (N+1) / (2 * L)`, which reduces to
  `avg_D * T / weighted_avg_solvetime`. When every solvetime equals `T` it returns
  the average difficulty unchanged.

The simulator feeds a hashrate timeline (baseline -> 4x jump -> crash to 0.5x)
through each algorithm and reports per-epoch block times, difficulty tracking,
recovery speed after each step, and overall quality. In default **deterministic**
mode each block takes exactly its expected solvetime (clean, reproducible output);
`--stochastic` draws real exponential solvetimes to show the same behaviour with
Poisson noise.

## Features

- Three faithful retarget algorithms behind one interface (`retarget.py`).
- Variable-hashrate timeline via piecewise segments; easy to edit.
- Deterministic mode (exact expectation) and stochastic mode (Poisson solvetimes).
- Metrics: per-epoch average block time, end-of-epoch difficulty vs equilibrium,
  blocks-to-recover after each hashrate step, and overall mean/stdev/%-on-target.
- ASCII difficulty-response sparklines (cp1252-safe) showing Bitcoin's lagging
  staircase vs the smooth per-block trackers.
- 12 standard-library unit tests verifying the algorithm math and simulation
  properties (convergence, difficulty proportional to hashrate, the 4x clamp,
  responsiveness ordering).

## Tech stack

- Python 3.8+ (developed on 3.13), **standard library only** -- `argparse`,
  `random`. No third-party dependencies.

## Installation

```bash
git clone https://github.com/arpitgupta369/difficulty-retarget-simulator.git
cd difficulty-retarget-simulator
# no dependencies to install -- pure standard library
python --version   # 3.8 or newer
```

## Usage

```bash
python simulate.py --demo
```

Expected output (deterministic mode is fully reproducible):

```
==========================================================================
Difficulty Retarget Simulator
==========================================================================
Target block time : 600 s     Blocks : 14112     Mode : deterministic (exact expectation)
Difficulty model  : solvetime = difficulty * 2^32 / hashrate

Hashrate timeline (x = multiple of baseline; equilibrium diff = x * target):
   blocks      1 - 4032   : 1.0x   (equilibrium difficulty 600)
   blocks   4033 - 8064   : 4.0x   (equilibrium difficulty 2400)
   blocks   8065 - 14112  : 0.5x   (equilibrium difficulty 300)

--------------------------------------------------------------------------
Average block time per 2016-block epoch  (target = 600 s)
--------------------------------------------------------------------------
epoch  blocks             Bitcoin-2016        EMA-50       LWMA-90
  1        1-2016              600.0         600.0         600.0
  2     2017-4032              600.3         600.0         600.0
  3     4033-6048              150.3         599.7         585.8
  4     6049-8064              600.3         600.0         600.0
  5     8065-10080            4800.6         602.3         647.6
  6    10081-12096            1200.3         600.0         600.0
  7    12097-14112             600.3         600.0         600.0

--------------------------------------------------------------------------
End-of-epoch difficulty  (equilibrium shown for reference)
--------------------------------------------------------------------------
epoch  blocks            equilibrium  Bitcoin-2016        EMA-50       LWMA-90
  1        1-2016              600           600           600           600
  2     2017-4032              600           600           600           600
  3     4033-6048             2400          2401          2400          2400
  4     6049-8064             2400          2401          2400          2400
  5     8065-10080             300           600           300           300
  6    10081-12096             300           300           300           300
  7    12097-14112             300           300           300           300

--------------------------------------------------------------------------
Recovery after each hashrate change
(blocks until the trailing 100-block avg block time is within 10% of target)
--------------------------------------------------------------------------
step at block  change          Bitcoin-2016        EMA-50       LWMA-90
         4033  1.0x -> 4.0x            2101           100           172
         8065  4.0x -> 0.5x            4121           100           202

--------------------------------------------------------------------------
Overall block-time quality (excluding first epoch warmup)
--------------------------------------------------------------------------
algorithm          mean (s)    stdev (s)    % on-target
Bitcoin-2016         1325.3       1584.2          50.0%
EMA-50                600.3         97.4          96.2%
LWMA-90               605.6        111.1          97.8%

--------------------------------------------------------------------------
Difficulty response over the run  (ramp '.:-=+*#%@', shared scale)
--------------------------------------------------------------------------
equilibrium    |.................-================.                         |
Bitcoin-2016   |..........................================-........         |
EMA-50         |.................-================.                         |
LWMA-90        |.................:================.                         |

Takeaway: Bitcoin's 2016-block epoch reacts in a lagging staircase, so
blocks run fast after a hashrate jump and painfully slow after a crash
(the 4x clamp caps how quickly difficulty can fall).  The per-block EMA
and LWMA controllers track the moving equilibrium within tens of blocks.
==========================================================================
```

How to read it: after the 4x hashrate jump at block 4033, Bitcoin keeps mining at
the old difficulty for a whole epoch (blocks come 4x too fast, ~150 s) and only
corrects at block 6048 -- ~2000 blocks of lag. After the crash to 0.5x, the 4x
clamp means difficulty can only *halve* per epoch, so blocks crawl at 8x target
(~4800 s) for one epoch and 2x (~1200 s) for the next before recovering. EMA and
LWMA re-lock onto the target within a couple hundred blocks in both directions.

Other commands:

```bash
python simulate.py --stochastic        # real Poisson solvetimes (noisy)
python simulate.py --blocks 20000 --target 120   # 2-minute target, longer run
python test_difficulty.py              # run the 12-test correctness suite
```

## Project structure

```
difficulty-retarget-simulator/
|-- retarget.py          # the three algorithms (Bitcoin epoch / EMA / LWMA)
|-- simulate.py          # simulation engine, metrics, and --demo CLI
|-- test_difficulty.py   # 12 unittest correctness checks (stdlib only)
|-- requirements.txt     # (no third-party dependencies)
|-- .gitignore
|-- LICENSE              # MIT
`-- README.md
```

## Security / Educational disclaimer

**This is an educational / reference implementation for learning how proof-of-work
difficulty adjustment works. It is NOT audited, NOT constant-time, and NOT for
production or for securing real funds or a real chain.** The block-discovery
process is a simplified Poisson model with a toy `WORK_PER_DIFF` constant, small
block counts, and clean parameters chosen for readability -- real networks deal
with timestamp manipulation, difficulty-1 target encoding (`nBits`), median-time
rules, and adversarial miners that this simulator deliberately omits. The
simulation's randomness (exponential solvetimes) comes from the stdlib `random`
module because it models *timing*, not secrets; any real key or nonce material
would use `secrets` / `os.urandom` instead. Do not copy these parameters into a
live consensus system.

---

Built by **Arpit Gupta** - [GitHub](https://github.com/arpitgupta369) . [LinkedIn](https://linkedin.com/in/arpit-gupta-060b302a7/)
