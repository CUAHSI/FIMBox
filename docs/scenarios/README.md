# Saved scenarios

Streamflow scenarios used for the Kentucky River July 2022 flood demonstration. Each scenario is a time series of hourly NWM retrospective streamflow for a set of NWM reaches, saved in the format FIMBox accepts.

| File | Purpose |
|---|---|
| [scenario_catalog.json](scenario_catalog.json) | Machine-readable index: one entry per scenario (slug, time window, start reach, navigation mode, reach count, peak flows, data sources). |
| [SCENARIOS.md](SCENARIOS.md) | Human-readable version of the catalog. Generated; do not edit by hand. |

## How these are created

Both files are written by [`notebooks/kentucky_2022/build_nwm_streamflow_scenarios.ipynb`](../../notebooks/kentucky_2022/build_nwm_streamflow_scenarios.ipynb) in its final "save scenario" cell. The notebook:

1. Finds upstream NWM reaches from a start reach with the USGS NLDI service.
2. Reads NWM v3.0 retrospective streamflow for those reaches and the chosen time window.
3. Builds one FIMBox scenario per timestep and saves it with a catalog entry.

Re-running the notebook with the same slug updates that scenario's entry (set `overwrite` to replace it).

## Scenario folders

Each scenario also has a folder named by its slug containing `scenarios.json` (loaded into FIMBox), `reach_streamflow.csv`, `metadata.json` and `reach_map.html`. The notebook writes them to the gitignored `data/output/kentucky_2022/<slug>/`. These are data products and are stored in the HydroShare resource under `scenario_data/`, not in this repository.

## Scenarios

| Slug | Window (UTC) | Reaches | Animation of the resulting FIMBox runs |
|---|---|---|---|
| `ky-mainstem-2022storm` | 2022-07-28 08Z to 2022-07-31 08Z | 90 | [hand_fim_flood_gif.ipynb](../../notebooks/kentucky_2022/hand_fim_flood_gif.ipynb) (`ky_mainstem_2022storm.gif`) |
| `ky-100k-tributaries-2022storm` | 2022-07-26 08Z to 2022-07-30 23Z | 829 | [hand_fim_flood_gif_ky_100k_tributaries.ipynb](../../notebooks/kentucky_2022/hand_fim_flood_gif_ky_100k_tributaries.ipynb) (`ky_100k_tributaries_2022storm.gif`) |
