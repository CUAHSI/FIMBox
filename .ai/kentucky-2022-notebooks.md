# Kentucky 2022 notebooks: revision handoff

Context for a session that revises the notebooks in `notebooks/kentucky_2022/` so others can run and reuse them. Branch: `CAM-1060-agu-science-usecase`. Written 2026-12-16.

## What this work is

The notebooks reconstruct the July 2022 eastern Kentucky flood (North Fork Kentucky River, HUC8 05100201, start reach 454154 near Jackson) with FIMBox: build hourly NWM streamflow scenarios, run HAND-FIM for each timestep, then make maps and animations. They support an AGU talk. The science framing is in [`docs/README.md`](../docs/README.md). The saved scenario catalog is in [`docs/scenarios/`](../docs/scenarios).

The notebooks were imported as-is (commit `0e42521`) with outputs cleared. They were written for one machine and one working directory, so they do not run from this repo yet.

## Where things live

| What | Where |
|---|---|
| Notebooks, scripts, docs | This repo |
| Run outputs, scenario files, GIFs, figures, QGIS, slides | HydroShare resource `d112e8fb152648618d3211a03d22cca3` (also the FIMBox workspace). Run outputs are under `KY_2022_FIMBox_Runs/jobs/<job_id>/outputs`. The user uploads there manually. |
| Local copies of all of the above, for testing | `FIMBox_Work` (a local folder kept outside this repository) (originals) and its `_staging/` subfolder (organized copies). Do not delete or reorganize. |

Local reference data for testing:
- Run outputs: `FIMBox_Work/HAND_FIM_Flood_GIF/cd05e18e-89bf-4ca8-9ace-2c15df6356d0/outputs` (mainstem, 73 timesteps) and `.../e6f9c14e-bfe3-4442-834d-f05eb925ca32/outputs` (100 km tributaries, 112 timesteps).
- Precipitation: `FIMBox_Work/precip_ky_2022/precip_output/` (`precip_huc05100201_hourly_mm.nc`, `huc05100201.geojson`).
- Scenario folders: `FIMBox_Work/_staging/hydroshare/scenario_data/`.

## Notebook inventory and known problems

| Notebook | Purpose | Known issues |
|---|---|---|
| `build_nwm_streamflow_scenarios` (renamed from `upstream_reaches_query`) | Find upstream or downstream NWM reaches with USGS NLDI, read NWM v3.0 retrospective streamflow, build and save scenarios, write the catalog | **Revised.** Finds the repo root, writes scratch files and slug folders to gitignored `data/output/kentucky_2022/`, and writes the catalog to `docs/scenarios/`. Slug, window and distance are still edited in cells. Dependencies are listed in `notebooks/kentucky_2022/requirements.txt` (pip) and a Software Requirements section; a first-cell check reports missing packages. Outside the repo it writes to `./output/` and skips the catalog. Tested by running all code cells against live NLDI/NWM with a throwaway slug. |
| `hand_fim_flood_gif` and `hand_fim_flood_gif_ky_100k_tributaries` | Mosaic the HAND-FIM outputs per timestep and make a flood GIF | Near-identical; differ only in job folder, title and GIF name. Hard-coded job folder paths. Candidates to merge into one parameterized notebook. |
| `fimbox_usgs_gage_scenarios` | Build scenarios from a USGS gage record | Relative output folder named by gage and reach. |
| `fimbox_huc8_one_hour_fresh` | Build a one-hour scenario for a whole HUC8 | Relative output folder. Written alongside a Streamlit prototype that is not in this repo. |
| `precip_map_july2022` | Precipitation maps and hyetograph for the event | Writes to `precip_output/`. The original had about 16 MB of embedded output, now cleared. |
| `tools/hyetograph_flood_gif.py` | Animated hyetograph with flooded area, same timesteps as the tributary GIF | Paths are relative to a parent directory that does not exist in this repo. Reads the precip `.nc` and run outputs. Needs `xarray`, `rasterio`, `matplotlib` and `imageio`; it was last run in a temporary environment. |

## Revision goals

1. No hard-coded local paths. One configuration cell (or arguments) for the data location, ideally with an option to read from HydroShare.
2. A short intro cell in each notebook: purpose, inputs, outputs, run order, runtime.
3. Merge the two GIF notebooks into one that takes the scenario slug and job folder as parameters.
4. Make `build_nwm_streamflow_scenarios` write the catalog to `docs/scenarios/` and keep `docs/scenarios/README.md` accurate.
5. Remove dead code and unused imports.
6. Add an environment file listing what the notebooks need. The repo uses Pixi (`pixi.toml`, Python 3.14); decide whether notebook dependencies go in a Pixi feature or a separate file.
7. Parameterize `tools/hyetograph_flood_gif.py` (CLI arguments for the precip file, run folder and output) and test it.
8. Keep notebooks committed with outputs cleared (`nbstripout` or equivalent).
9. Never commit credentials, tokens or local absolute paths.

## Working rules

- Read `AGENTS.md` and `.ai/CONTEXT.md` first; this file is an addition to them.
- Make one commit per notebook so changes are reviewable.
- Run each revised notebook against the local reference data before committing.
- Do not push or open a PR without being asked.
- If the repo layout changes, update `docs/README.md`, `docs/scenarios/README.md` and this file.
- HydroShare login and uploads are done by the user; do not handle their credentials.

## Next up

- After the user tests `build_nwm_streamflow_scenarios`, revise `hand_fim_flood_gif`; merging it with the tributaries notebook is pending the user's go-ahead.

## Open questions for the user

- Should notebooks download inputs from HydroShare automatically, or assume the user has them locally?
- Is a merged GIF notebook acceptable, or should both stay as separate examples?
- Where should the notebooks' dependencies go (Pixi feature or separate file)?
