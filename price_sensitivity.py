"""
Hydrogen price sensitivity (revision 1, package D; R3-3, R3-5).

For every hydrogen price, the system is re-sized with the strategic model and
then operated with the tactical model for all foresight horizons. The
shortfall penalty stays at twice the hydrogen price (Section 2.4); the storage
value vs does not depend on the hydrogen price (Eq. (18)).

A transport cost of c EUR/kg borne by the operator has the same effect as a
price that is c EUR/kg lower, so the results also cover R3-5.

Results:
    results/price_results.csv  one row per price, scenario and horizon
    results/price_summary.csv  one row per price and scenario (sizing, 24 h values, L95)

Examples:
    python price_sensitivity.py                           # 4, 5, 6, 7, 8 EUR/kg
    python price_sensitivity.py --prices 3 4 5 6 7 8 9    # other prices
    python price_sensitivity.py --timeseries data/example_timeseries.csv --hours 96   # quick test
"""
from __future__ import annotations

import argparse
import dataclasses
import math
from pathlib import Path

import gurobipy as gp
import pandas as pd

from inputs import MWH_PER_TONNE_H2, load_parameters, load_timeseries
from reference_cases import reference_cases
from strategic_model import solve_strategic
from tactical_model import simulate

PRICES_EUR_PER_KG = [4.0, 5.0, 6.0, 7.0, 8.0]   # base case: 6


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
    ap.add_argument("--prices", type=float, nargs="+", default=PRICES_EUR_PER_KG,
                    help="hydrogen prices in EUR/kg")
    a = ap.parse_args()

    par = load_parameters(a.params)
    ts = load_timeseries(a.timeseries, a.hours)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    env = gp.Env(params={"OutputFlag": 0})

    curtail_profit = reference_cases(ts, par)[1]["profit"]   # independent of the hydrogen price

    rows, summary = [], []
    for price_kg in a.prices:
        ph = price_kg * 1000.0 / MWH_PER_TONNE_H2               # EUR/MWh_H2
        p = dataclasses.replace(par, h2_price=ph, shortfall_penalty=2.0 * ph)
        for hmax in p.max_delivery_scenarios:
            st = solve_strategic(ts, p, hmax, env=env)
            case = []
            for L in p.horizons:
                s = simulate(ts, p, st.units, L, hmax, env=env).summary
                case.append({"h2_price_EUR_per_kg": price_kg, **s})

            pf = next(r for r in case if r["horizon_h"] >= ts.hours)   # L = N
            gain = pf["profit"] - curtail_profit
            for r in case:
                r["share_of_perfect_foresight_pct"] = 100.0 * r["profit"] / pf["profit"]
                r["incremental_recovery_pct"] = (100.0 * (r["profit"] - curtail_profit) / gain
                                                 if gain > 0 else math.nan)

            d = next((r for r in case if r["horizon_h"] == 24), case[0])
            ss = st.summary
            summary.append({
                "h2_price_EUR_per_kg": price_kg,
                "scenario": ss["scenario"],
                "electrolyzer_MW": ss["electrolyzer_MW"],
                "compressor_kg_per_h": ss["compressor_kg_per_h"],
                "storage_t": ss["storage_t"],
                "fuel_cell_MW_el": ss["fuel_cell_MW_el"],
                "profit_strategic_MEUR": ss["profit"] / 1e6,
                "change_vs_curtail_pct": 100.0 * (ss["profit"] - curtail_profit) / curtail_profit,
                "mip_gap": ss.get("mip_gap"),
                "profit_PF_MEUR": pf["profit"] / 1e6,
                "profit_24h_MEUR": d["profit"] / 1e6,
                "shortfall_24h_t": d["h2_shortfall_t"],
                "share_1h_pct": case[0]["share_of_perfect_foresight_pct"],
                "share_24h_pct": d["share_of_perfect_foresight_pct"],
                "incremental_24h_pct": d["incremental_recovery_pct"],
                "L95_total_h": first_horizon(case, "share_of_perfect_foresight_pct"),
                "L95_incremental_h": first_horizon(case, "incremental_recovery_pct"),
            })
            r = summary[-1]
            print(f"{price_kg:4.1f} EUR/kg {r['scenario']:9s} ely {r['electrolyzer_MW']:4.0f} MW, "
                  f"storage {r['storage_t']:5.2f} t, {r['change_vs_curtail_pct']:+6.1f} % vs Curtail | "
                  f"24 h: {r['share_24h_pct']:5.1f} % total, {r['incremental_24h_pct']:6.1f} % incr. | "
                  f"L95 {r['L95_total_h']} / {r['L95_incremental_h']} h")
            rows.extend(case)

    pd.DataFrame(rows).to_csv(out / "price_results.csv", index=False)
    pd.DataFrame(summary).to_csv(out / "price_summary.csv", index=False)
    print(f"\nResults written to {out.resolve()}")


if __name__ == "__main__":
    main()
