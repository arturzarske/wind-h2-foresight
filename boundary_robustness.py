"""
Robustness of the foresight results to the block boundaries (revision 1, package A; R1-1).

Reviewer 1 asks whether the jump at L = 24 h is partly caused by the blocks ending
exactly at the daily shipping hour. Two variants are compared with the
non-overlapping blocks of the paper (installed units fixed at the base sizing):

  shifted  Non-overlapping blocks of length L whose boundaries lie `offset` hours
           after a shipping hour (offsets 6, 12, 18 h; offset 0 = the paper, which
           must reproduce results/tactical_results.csv). The first block is shorter.
           For L = 12 h, offsets 6 and 18 h are the same and 12 h equals the paper.
  rolling  Rolling horizon: every `update` hours (default 1 h) the next L hours are
           optimized and only the first `update` hours are implemented. The
           foresight is then L in every hour, whereas a block gives L at its start
           and only 1 h at its end.

All variants use the same storage value vs at the end of each optimization window.
Shares and incremental recovery refer to the paper's perfect-foresight run (L = N).

Results:
    results/boundary_results.csv   one row per variant, offset/update, scenario and horizon

Examples:
    python boundary_robustness.py                                    # full run (about 30-40 min)
    python boundary_robustness.py --no-rolling                       # shifted blocks only
    python boundary_robustness.py --timeseries data/example_timeseries.csv --hours 144 \
        --shift-horizons 12 24 48 --rolling-horizons 6 12 24 --out results_test   # quick test
"""
from __future__ import annotations

import argparse
import math
import time
from pathlib import Path

import gurobipy as gp
import numpy as np
import pandas as pd

from inputs import load_parameters, load_timeseries, scenario_name
from reference_cases import reference_cases
from strategic_model import solve_strategic
from system import summarize
from tactical_model import simulate, solve_block

OFFSETS_H = [0, 6, 12, 18]                        # 0 = blocks as in the paper
SHIFT_HORIZONS_H = [12, 24, 48, 72, 120, 168]
ROLLING_HORIZONS_H = [2, 4, 6, 8, 12, 24, 48, 72, 120, 168]   # L = 1 h equals the blocks
ROLLING_SCENARIOS = [2.0, 4.0, 6.0, math.inf]     # max. daily delivery (t/d)


def run_windows(ts, par, units, hmax, windows, keep, vs, env):
    """Solve the windows [t0, t1) in order and keep the first `keep(t0, t1)` hours of each."""
    parts, hs = [], par.initial_storage
    for t0, t1 in windows:
        values, _, _ = solve_block(ts.wind[t0:t1], ts.price[t0:t1], par, units, hs, t0,
                                   hmax, vs, env)
        k = keep(t0, t1)
        parts.append({key: arr[:k] for key, arr in values.items()})
        hs = values["hs"][k - 1]
    return pd.DataFrame({key: np.concatenate([p[key] for p in parts]) for key in parts[0]})


def shifted_blocks(ts, par, units, hmax, horizon, offset, vs, env):
    """Non-overlapping blocks of length `horizon` whose boundaries lie `offset` hours
    (0 < offset < horizon) after a block boundary of the paper; the first block is shorter."""
    n = ts.hours
    starts = sorted({0, *range(offset, n, horizon)})
    windows = list(zip(starts, starts[1:] + [n]))
    return run_windows(ts, par, units, hmax, windows, lambda t0, t1: t1 - t0, vs, env)


def rolling_horizon(ts, par, units, hmax, horizon, update, vs, env):
    """Re-optimize every `update` hours over the next `horizon` hours; implement `update` hours."""
    n = ts.hours
    windows = [(t, min(t + max(horizon, update), n)) for t in range(0, n, update)]
    return run_windows(ts, par, units, hmax, windows,
                       lambda t0, t1: min(update, t1 - t0), vs, env)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--params", default="parameters.toml")
    ap.add_argument("--timeseries", default="data/timeseries.csv")
    ap.add_argument("--hours", type=int, default=None, help="use only the first N hours (testing)")
    ap.add_argument("--out", default="results", help="output folder")
    ap.add_argument("--offsets", type=int, nargs="+", default=OFFSETS_H)
    ap.add_argument("--shift-horizons", type=int, nargs="+", default=SHIFT_HORIZONS_H)
    ap.add_argument("--rolling-horizons", type=int, nargs="+", default=ROLLING_HORIZONS_H)
    ap.add_argument("--rolling-scenarios", type=float, nargs="+", default=ROLLING_SCENARIOS,
                    help="max. daily delivery of the scenarios for the rolling horizon (inf allowed)")
    ap.add_argument("--update", type=int, default=1, help="re-optimization interval (h)")
    ap.add_argument("--no-shifted", action="store_true", help="skip the shifted blocks")
    ap.add_argument("--no-rolling", action="store_true", help="skip the rolling horizon")
    a = ap.parse_args()

    par = load_parameters(a.params)
    ts = load_timeseries(a.timeseries, a.hours)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    env = gp.Env(params={"OutputFlag": 0})
    vs = par.storage_value(ts.price)
    curtail_profit = reference_cases(ts, par)[1]["profit"]

    rows = []

    def record(variant, hourly, units, hmax, horizon, offset, update, pf, seconds):
        s = summarize(hourly, par, units)
        gain = pf - curtail_profit
        rows.append({
            "variant": variant, "offset_h": offset, "update_h": update,
            "scenario": scenario_name(hmax), "horizon_h": horizon,
            "profit": s["profit"], "shortfall_penalty": s["shortfall_penalty"],
            "h2_shortfall_t": s["h2_shortfall_t"],
            "share_of_perfect_foresight_pct": 100.0 * s["profit"] / pf,
            "incremental_recovery_pct": 100.0 * (s["profit"] - curtail_profit) / gain if gain > 0 else math.nan,
            "runtime_s": seconds,
        })
        r = rows[-1]
        print(f"{variant:8s} offset {offset:2d} h, update {update:3d} h | {r['scenario']:9s} "
              f"L = {horizon:5d} h: {r['share_of_perfect_foresight_pct']:5.1f} % total, "
              f"{r['incremental_recovery_pct']:6.1f} % incr., {r['h2_shortfall_t']:6.1f} t short "
              f"({seconds:.0f} s)")

    for hmax in par.max_delivery_scenarios:
        units = solve_strategic(ts, par, hmax, env=env).units
        pf = simulate(ts, par, units, ts.hours, hmax, env=env).summary["profit"]   # L = N

        if not a.no_shifted:
            for L in a.shift_horizons:
                done = set()
                for offset in a.offsets:
                    eff = offset % L                     # e.g. 18 h with L = 12 h equals 6 h
                    if L >= ts.hours or eff in done:
                        continue
                    done.add(eff)
                    t = time.perf_counter()
                    if eff == 0:                         # the paper's blocks (check against run_all)
                        hourly = simulate(ts, par, units, L, hmax, env=env).hourly
                    else:
                        hourly = shifted_blocks(ts, par, units, hmax, L, eff, vs, env)
                    record("shifted", hourly, units, hmax, L, eff, 0, pf, time.perf_counter() - t)

        if not a.no_rolling and any(math.isclose(hmax, x) or (math.isinf(hmax) and math.isinf(x))
                                    for x in a.rolling_scenarios):
            for L in a.rolling_horizons:
                t = time.perf_counter()
                hourly = rolling_horizon(ts, par, units, hmax, L, a.update, vs, env)
                record("rolling", hourly, units, hmax, L, 0, a.update, pf, time.perf_counter() - t)

        pd.DataFrame(rows).to_csv(out / "boundary_results.csv", index=False)   # save as we go

    print(f"\nResults written to {(out / 'boundary_results.csv').resolve()}")


if __name__ == "__main__":
    main()
