# Wind–hydrogen foresight models
[![DOI](https://zenodo.org/badge/1448321011.svg)](https://doi.org/10.5281/zenodo.24013663)

Optimization models used in the article

> A. Zarske, B. Samuelsson, *Assessment of the influence of foresight length on the
> profitability of wind–hydrogen systems*, International Journal of Hydrogen Energy
> (under review). <!-- TODO: replace by the DOI of the article once published -->

The models size and operate a hydrogen system (PEM electrolyzers, compressors, pressurized
storage, fuel cells) attached to an existing, grid-connected wind farm. Hydrogen is sold
once per day under a purchase agreement with a minimum and a maximum daily delivery.

* **Strategic model** (MILP): optimal numbers of units under perfect foresight of one year.
* **Tactical model** (LP): operation of the sized system by sequential block-wise
  optimization, where the block length is the foresight horizon (1 h … 1 year).
  Variants with shifted block boundaries and with a rolling horizon test the
  robustness of this formulation.

## Files

| File | Content | Paper |
|---|---|---|
| `strategic_model.py` | Sizing MILP under perfect foresight | Sec. 3.2, Eqs. (2)–(17) |
| `tactical_model.py` | Sequential block-wise operation, value of stored hydrogen | Sec. 3.3, Eqs. (18)–(20) |
| `system.py` | System constraints shared by both models | Eqs. (5)–(16) |
| `reference_cases.py` | Wind farm without hydrogen (Base, Curtail) | Sec. 3.4, Eqs. (21)–(23) |
| `run_all.py` | All scenarios and horizons, incl. incremental recovery and L95 (Tables 3–4, Figs. 2–5) | Sec. 4.1–4.2 |
| `boundary_robustness.py` | Shifted block boundaries and rolling horizon (Fig. 6, Table 5) | Sec. 3.3, 4.2 |
| `dispatch_week.py` | Hourly operation in a period of low wind (Fig. 7) | Sec. 4.2 |
| `sensitivity.py` | Minimum delivery, storage value and shortfall penalty at fixed sizing (Fig. 8, Table 6) | Sec. 4.3 |
| `price_sensitivity.py` | Hydrogen price 4–8 €/kg with re-sizing (Table 7) | Sec. 4.3 |
| `compressor_energy.py` | Compression energy 30 → 250 bar with CoolProp (parameter CE) | Sec. 2.3 |
| `inputs.py` | Reading of parameters and time series | Sec. 3.1 |
| `parameters.toml` | All model parameters with units and paper symbols | Table 1, Sec. 2 |
| `data/example_timeseries.csv` | **Synthetic** example time series (see below) | – |

## Installation

Requires Python ≥ 3.11 and [Gurobi](https://www.gurobi.com) 13 with a licence
(free for academic use).

```bash
conda env create -f environment.yml
conda activate wind-h2-foresight
```

or `pip install -r requirements.txt`. The pip version of `gurobipy` includes a
size-limited licence, which is enough for the quick tests below but not for a full year.

## Input data

`parameters.toml` contains all parameters used in the paper. The hourly time series are
read from a CSV file with one row per hour:

```
hour,wind_power_MWh,price_EUR_per_MWh
1,17.335,39.66
2,14.961,48.49
...
```

`wind_power_MWh` is the available wind power P_i, and `price_EUR_per_MWh` is the
day-ahead price PE_i (before the grid fee). A full year has 8760 rows.

**The measured production data of the wind farm used in the paper are confidential and
are not included.** Day-ahead prices for bidding zone SE3 are available from the
[ENTSO-E Transparency Platform](https://transparency.entsoe.eu).
`data/example_timeseries.csv` contains *synthetic* data for a fictitious 36 MW wind farm,
so that the code can be run without the original data; results obtained with it do not
correspond to those in the paper.

## Usage

All scripts expect the time series in `data/timeseries.csv` and write their results to
`results/`. Run times refer to a laptop with an Apple M3 processor.

| Command | Results | Run time |
|---|---|---|
| `python run_all.py` | `strategic_results.csv`, `tactical_results.csv` | a few minutes |
| `python boundary_robustness.py` | `boundary_results.csv` | ~25 min |
| `python dispatch_week.py --start-day 64 --days 11` | `dispatch_week.csv`, `dispatch_week_summary.csv` | ~1 min |
| `python sensitivity.py` | `sensitivity_results.csv`, `sensitivity_summary.csv` | ~16 min |
| `python price_sensitivity.py` | `price_results.csv`, `price_summary.csv` | ~6 min |

Quick tests with the synthetic data (run with the size-limited pip licence):

```bash
python run_all.py --timeseries data/example_timeseries.csv --hours 96
python boundary_robustness.py --timeseries data/example_timeseries.csv --hours 144 \
    --shift-horizons 12 24 48 --rolling-horizons 6 12 24 --out results_test
python dispatch_week.py --timeseries data/example_timeseries.csv --hours 144 --days 3 \
    --out results_test
```

`results/strategic_results.csv` contains the installed units, revenues, costs, profit and
use of wind electricity per scenario (incl. Base and Curtail) and the electrolyzer
utilization. `results/tactical_results.csv` contains the profit, shortfall penalty, share of
the perfect-foresight profit and incremental recovery for every scenario and foresight
horizon. Add `--hourly` to `run_all.py` to also save the hourly operation of every run.
Each script lists its options with `--help`.

Single runs:

```bash
python strategic_model.py --max-delivery 4
python tactical_model.py --max-delivery 4 --horizon 24 \
    --electrolyzers 12 --compressors 8 --storage 249 --fuel-cells 0
python compressor_energy.py
```

## Modelling conventions

* Hourly time step; energy (MWh) and power (MW) are numerically equal.
* Hydrogen quantities in MWh based on the lower heating value, 1 t = 33.3 MWh.
* Hydrogen is shipped in the last hour of every day (hours 24, 48, …); deliveries below
  the minimum are allowed but penalized, the maximum is a hard limit.
* Hydrogen left in storage at the end of a block or rolling-horizon window is valued at
  vs = (mean price − grid fee) / electrolyzer efficiency, Eq. (18).
* Storage is empty at the start of the year; the strategic model also requires an empty
  storage at the end of the year, the tactical model does not.
* The strategic model is solved to proven optimality (relative MIP gap 0, set in
  `[solver]` of `parameters.toml`); otherwise Gurobi default settings are used.

## Citation

If you use this code, please cite the article above and this software. The results in the
article were produced with v1.2.0; the DOI of each version is listed on the
[Zenodo record](https://doi.org/10.5281/zenodo.24013663).

## Licence

MIT, see `LICENSE`.
