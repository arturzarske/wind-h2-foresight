"""
Sensitivity analysis of the tactical model (revision 1, packages B and C).

The installed units and the upper delivery bound stay fixed at the base sizing
of the strategic model. One parameter is varied at a time:

    min_delivery_t_per_day : minimum daily delivery HSDL in t/d          (base 1)
    storage_value_factor   : factor on the storage value vs, Eq. (18)    (base 1)
    penalty_EUR_per_kg     : shortfall penalty SP in EUR/kg              (base 12)

Every case is simulated for all foresight horizons. Its perfect-foresight
reference is its own run with L = N, so shares and incremental recovery are
comparable across cases.

Results:
    results/sensitivity_results.csv  one row per case, scenario and horizon
    results/sensitivity_summary.csv  one row per case and scenario (24 h values, L95)

Examples:
    python sensitivity.py                                  # all three parameters
    python sensitivity.py --only min_delivery_t_per_day    # one parameter
    python sensitivity.py --timeseries data/example_timeseries.csv --hours 96   # quick test
"""
from __future__ import annotations

import argparse
import dataclasses
import math
from pathlib import Path

import gurobipy as gp
import numpy as np
import pandas as pd

from inputs import MWH_PER_TONNE_H2, Parameters, load_parameters, load_timeseries
from reference_cases import reference_cases
from strategic_model import solve_strategic
from tactical_model import simulate

# Values tested (the base case is included in every list as a check)
MIN_DELIVERY_T = [0.0, 0.5, 1.0, 1.5]               # t/d
VS_FACTORS = [0.0, 0.5, 1.0, 1.5, 2.0, 3.0]         # x base vs; 3 x 54.9 = 165 < PH = 180
PENALTY_EUR_PER_KG = [6.0, 9.0, 12.0, 18.0, 24.0]   # 1 to 4 x the hydrogen price

PARAMETERS = ("min_delivery_t_per_day", "storage_value_factor", "penalty_EUR_per_kg")


def cases(par: Parameters, prices: np.ndarray):
    """Yield (parameter, value, modified parameters) for every case."""
    for x in MIN_DELIVERY_T:
        yield "min_delivery_t_per_day", x, dataclasses.replace(par, min_delivery_t=x)

    # Also test the submitted storage value (price before the grid fee), as asked by R3-2
    avg = par.average_price if par.average_price is not None else float(np.mean(prices))
    gross = avg / (avg - par.grid_fee)
    for f in sorted(set(VS_FACTORS) | {round(gross, 4)}):
        yield "storage_value_factor", f, dataclasses.replace(par, storage_value_factor=f)

    for sp in PENALTY_EUR_PER_KG:
        yield "penalty_EUR_per_kg", sp, dataclasses.replace(
            par, shortfall_penalty=sp * 1000.0 / MWH_PER_TONNE_H2)


def first_horizon(rows: list[dict], key: str, level: float = 95.0):
    """Shortest analysed horizon at which `key` reaches `level` (rows sorted by horizon)."""
    return next((r["horizon_h"] for r in rows if r[key] >= level), None)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--params", default="parameters.toml")
    ap.add_argument("--timeseries", default="data/timeseries.csv")
    ap.add_argument("--hours", type=int, default=None, help="use only the first N hours (testing)")
    ap.add_argument("--out", default="results", help="output folder")
    ap.add_argument("--only", choices=PARAMETERS, help="vary only this parameter")
    a = ap.parse_args()

    par = load_parameters(a.params)
    ts = load_timeseries(a.timeseries, a.hours)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    env = gp.Env(params={"OutputFlag": 0})

    curtail_profit = reference_cases(ts, par)[1]["profit"]

    # Base sizing: strategic model with the base parameters, fixed in all cases
    units = {}
    for hmax in par.max_delivery_scenarios:
        st = solve_strategic(ts, par, hmax, env=env)
        units[hmax] = st.units
        u = st.units
        print(f"{st.summary['scenario']:9s} base sizing: {u.electrolyzers} ely, "
              f"{u.compressors} comp, {u.storage} storage, {u.fuel_cells} FC units")

    rows, summary = [], []
    for name, value, p in cases(par, ts.price):
        if a.only and name != a.only:
            continue
        for hmax in par.max_delivery_scenarios:
            case = []
            for L in par.horizons:
                s = simulate(ts, p, units[hmax], L, hmax, env=env).summary
                case.append({"parameter": name, "value": value, **s})

            pf = next(r for r in case if r["horizon_h"] >= ts.hours)   # L = N
            gain = pf["profit"] - curtail_profit
            for r in case:
                r["share_of_perfect_foresight_pct"] = 100.0 * r["profit"] / pf["profit"]
                r["incremental_recovery_pct"] = (100.0 * (r["profit"] - curtail_profit) / gain
                                                 if gain > 0 else math.nan)

            d = next((r for r in case if r["horizon_h"] == 24), case[0])
            summary.append({
                "parameter": name,
                "value": value,
                "scenario": pf["scenario"],
                "storage_value_EUR_per_MWh": pf["storage_value_EUR_per_MWh"],
                "profit_PF_MEUR": pf["profit"] / 1e6,
                "shortfall_PF_t": pf["h2_shortfall_t"],
                "profit_24h_MEUR": d["profit"] / 1e6,
                "shortfall_24h_t": d["h2_shortfall_t"],
                "share_24h_pct": d["share_of_perfect_foresight_pct"],
                "incremental_24h_pct": d["incremental_recovery_pct"],
                "L95_total_h": first_horizon(case, "share_of_perfect_foresight_pct"),
                "L95_incremental_h": first_horizon(case, "incremental_recovery_pct"),
            })
            r = summary[-1]
            print(f"{name} = {value:<7g} {r['scenario']:9s} 24 h: {r['share_24h_pct']:5.1f} % total, "
                  f"{r['incremental_24h_pct']:6.1f} % incremental, {r['shortfall_24h_t']:6.1f} t short | "
                  f"L95 {r['L95_total_h']} / {r['L95_incremental_h']} h")
            rows.extend(case)

    pd.DataFrame(rows).to_csv(out / "sensitivity_results.csv", index=False)
    pd.DataFrame(summary).to_csv(out / "sensitivity_summary.csv", index=False)
    print(f"\nResults written to {out.resolve()}")


if __name__ == "__main__":
    main()