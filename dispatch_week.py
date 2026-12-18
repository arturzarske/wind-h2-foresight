"""
Dispatch in a representative week (revision 1, R3-7).

For one scenario (default H2 (4)) with the installed units of the strategic model, the
operation is simulated with non-overlapping blocks for the horizons in --horizons
(default 1 h, 24 h and the whole year = perfect foresight) and with a rolling horizon of
--rolling hours (default 48 h). The script then selects the week (--days consecutive days)
with the largest hydrogen shortfall at --select-horizon (default 24 h) and no shortfall
under perfect foresight, and writes the hourly operation of that week.

Results:
    results/dispatch_week.csv          hourly values of the selected week
                                       (P, PE and, per variant, ee, hs, hsold, hshort)
    results/dispatch_week_summary.csv  wind, price and shortfall per day and variant

Examples:
    python dispatch_week.py
    python dispatch_week.py --start-day 150          # show a given week (day index from 0)
    python dispatch_week.py --timeseries data/example_timeseries.csv --hours 144 --days 3 \
        --out results_test                            # quick test
"""
from __future__ import annotations

import argparse
import datetime as dt
import math
from pathlib import Path

import gurobipy as gp
import numpy as np
import pandas as pd

from boundary_robustness import rolling_horizon
from inputs import HOURS_PER_DAY, MWH_PER_TONNE_H2, load_parameters, load_timeseries, scenario_name
from strategic_model import solve_strategic
from tactical_model import simulate


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--params", default="parameters.toml")
    ap.add_argument("--timeseries", default="data/timeseries.csv")
    ap.add_argument("--hours", type=int, default=None, help="use only the first N hours (testing)")
    ap.add_argument("--out", default="results", help="output folder")
    ap.add_argument("--max-delivery", type=float, default=4.0, help="scenario, t/d (inf allowed)")
    ap.add_argument("--horizons", type=int, nargs="+", default=[1, 24, 8760],
                    help="block horizons; values >= the number of hours mean perfect foresight")
    ap.add_argument("--rolling", type=int, default=48, help="rolling horizon in h (0 = none)")
    ap.add_argument("--select-horizon", type=int, default=24,
                    help="block horizon whose shortfall selects the week")
    ap.add_argument("--days", type=int, default=7, help="length of the window in days")
    ap.add_argument("--start-day", type=int, default=None,
                    help="first day of the window (0-based); default: selected automatically")
    ap.add_argument("--start-date", default="2023-07-01", help="date of the first hour of the data")
    a = ap.parse_args()

    par = load_parameters(a.params)
    ts = load_timeseries(a.timeseries, a.hours)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    env = gp.Env(params={"OutputFlag": 0})
    hmax = a.max_delivery
    n_days = ts.hours // HOURS_PER_DAY

    units = solve_strategic(ts, par, hmax, env=env).units
    print(f"{scenario_name(hmax)}: {units}")

    # Hourly operation of every variant
    runs = {}
    for L in a.horizons:
        L = min(L, ts.hours)
        name = "PF" if L == ts.hours else f"L{L}"
        runs[name] = simulate(ts, par, units, L, hmax, env=env).hourly
        print(f"  blocks  {name:5s} done")
    if a.rolling:
        vs = par.storage_value(ts.price)
        runs[f"R{a.rolling}"] = rolling_horizon(ts, par, units, hmax, a.rolling, 1, vs, env)
        print(f"  rolling R{a.rolling} done")
    if "PF" not in runs:
        raise SystemExit("Include the whole year in --horizons (perfect foresight).")

    # Shortfall per day (t); hshort is recorded at the shipping hour
    def daily_short(h):
        x = h["hshort"].to_numpy()[: n_days * HOURS_PER_DAY]
        return x.reshape(n_days, HOURS_PER_DAY).sum(axis=1) / MWH_PER_TONNE_H2

    short = {k: daily_short(v) for k, v in runs.items()}
    sel = f"L{a.select_horizon}"
    if sel not in short:
        raise SystemExit(f"--select-horizon {a.select_horizon} must be one of --horizons.")

    # Select the window
    if a.start_day is not None:
        d0 = a.start_day
    else:
        best, d0 = -1.0, 0
        for d in range(n_days - a.days + 1):
            if short["PF"][d:d + a.days].sum() > 1e-6:
                continue                                    # perfect foresight must not miss
            score = short[sel][d:d + a.days].sum()
            if score > best:
                best, d0 = score, d
        if best < 0:
            print("[warning] every window has shortfalls under perfect foresight; "
                  "taking the window with the largest shortfall at the selection horizon.")
            d0 = int(np.argmax([short[sel][d:d + a.days].sum()
                                for d in range(n_days - a.days + 1)]))
    t0, t1 = d0 * HOURS_PER_DAY, (d0 + a.days) * HOURS_PER_DAY
    start = dt.date.fromisoformat(a.start_date) + dt.timedelta(days=d0)

    # Hourly output
    week = pd.DataFrame({
        "hour": np.arange(t0 + 1, t1 + 1),                  # 1-based, as in the paper
        "hour_of_window": np.arange(t1 - t0),
        "P_MWh": ts.wind[t0:t1],
        "PE_EUR_per_MWh": ts.price[t0:t1],
    })
    for k, h in runs.items():
        week[f"ee_{k}_MWh"] = h["ee"].to_numpy()[t0:t1]
        week[f"hs_{k}_t"] = h["hs"].to_numpy()[t0:t1] / MWH_PER_TONNE_H2
        week[f"hsold_{k}_t"] = h["hsold"].to_numpy()[t0:t1] / MWH_PER_TONNE_H2
        week[f"hshort_{k}_t"] = h["hshort"].to_numpy()[t0:t1] / MWH_PER_TONNE_H2
    week.to_csv(out / "dispatch_week.csv", index=False)

    # Daily summary
    days = range(d0, d0 + a.days)
    summary = pd.DataFrame({
        "day": list(days),
        "date": [(dt.date.fromisoformat(a.start_date) + dt.timedelta(days=d)).isoformat() for d in days],
        "mean_wind_MW": [ts.wind[d * 24:(d + 1) * 24].mean() for d in days],
        "mean_price_EUR_per_MWh": [ts.price[d * 24:(d + 1) * 24].mean() for d in days],
        **{f"shortfall_{k}_t": short[k][d0:d0 + a.days] for k in runs},
    })
    summary.to_csv(out / "dispatch_week_summary.csv", index=False)

    print(f"\nSelected window: days {d0}-{d0 + a.days - 1}, starting {start.isoformat()} "
          f"(hours {t0 + 1}-{t1})")
    print(summary.round(2).to_string(index=False))
    print(f"\nResults written to {(out / 'dispatch_week.csv').resolve()}")


if __name__ == "__main__":
    main()
