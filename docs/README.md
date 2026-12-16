# FIMBox science use case: Kentucky River, July 2022

This document describes the science demonstration built on FIMBox, a configurable, cloud-native workflow for HAND-based flood inundation mapping aligned with NOAA OWP tools. The aim is to show that a researcher can reconstruct a historical flood, vary the scenario, and share the whole experiment so someone else can rerun it.

## Science stages

1. **Reconstruct a historical flood.** Retrieve NWM retrospective streamflow for a set of reaches and run FIMBox for each timestep. Example: the July 2022 eastern Kentucky flood on the North Fork Kentucky River (HUC8 05100201, start reach 454154 near Jackson).
2. **Create and compare scenario variants.** Change the streamflow (for example a uniform percentage change) or map inundation at flood-category thresholds (minor, moderate, major) from retrospective flow quantiles. Compare maps and area metrics against the baseline.
3. **Reproduce and share.** Save scenario definitions, run details and outputs so another researcher can rerun the analysis without manual data staging.

This is a within-model sensitivity experiment. It is not a validation of model accuracy against observations or other flood maps.

## Repository contents

| Location | Contents |
|---|---|
| [`notebooks/kentucky_2022/`](../notebooks/kentucky_2022) | Notebooks that build scenarios, run FIMBox and make figures and animations. |
| [`docs/scenarios/`](scenarios) | Saved scenario catalog and how it was generated. |
| [`tools/`](../tools) | Standalone scripts (for example the animated hyetograph). |

Large inputs and outputs (scenario files, rasters, GIFs, figures, QGIS projects, slides) are kept in the HydroShare resource `d112e8fb152648618d3211a03d22cca3`, which is also the FIMBox workspace where the runs were executed. Run outputs are under `KY_2022_FIMBox_Runs/`.

## Reproducibility

Reproducible means another researcher can access the inputs and environment and rerun the documented workflow without developer support or local-only resources. For FIMBox this covers the whole data cycle, not just the final files: input retrieval from cloud sources, containerized execution, output storage and scenario provenance.

Each run should record at least:

| Field | Description |
|---|---|
| Identifiers | Experiment, scenario and job IDs. |
| Scenario input | Exact submitted JSON and its SHA-256. |
| Streamflow | Reach IDs, units (m³/s), ISO-8601 timestamps, source, version and retrieval method. |
| Software | FIMBox version, FIM backend version, container digest. |
| Data versions | HAND and rating-curve dataset IDs and versions. |
| Execution | Run settings, status, start and finish times. |
| Outputs | Stable output and log locations and their access permissions. |
| Variants | Baseline scenario ID and the exact parameters changed. |
| Comparison | Raster CRS, resolution, extent, nodata policy and area metrics. |

If a field cannot be captured, mark it as not available rather than assuming a value. Never store credentials or tokens in manifests, notebooks or the repository; use environment variables or the documented login flow.

Notebook conventions:

- No hard-coded local paths. Configure data locations in one cell or through arguments.
- Commit notebooks with outputs cleared.
- State required packages and the FIMBox version used.

## Terminology

- **Repeatable:** the same workflow can be rerun under documented conditions.
- **Reproducible:** an independent researcher can rerun it from shared inputs and environment.
- **Sensitivity test:** the difference between two runs under a controlled parameter change.
- **Verification:** evidence that the software produces the expected output for a known case.
- **Validation:** comparison of model results against independent observations. Not part of this demonstration.
