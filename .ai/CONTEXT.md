# FIMBox — Project Context (Python Files)

This document summarizes the purpose of every Python file in the repository, to
give future work quick orientation without re-reading all source files.

Domain terminology is recorded in [`GLOSSARY.md`](../GLOSSARY.md).
[`docs/workspaces-spec.md`](../docs/workspaces-spec.md) records CAM-1524's
collaborative workspace contract. API/UI/CLI/SDK require authenticated workspace
selection; creation requires an empty subprefix under a HydroShare resource's
`<resource_id>/data/contents/`. There is no anonymous/local submission, legacy
archive import, or shared deletion.

## Project overview

FIMBox provides a FastAPI/Celery service, a generated Python SDK, and a local HTTP CLI
for running CUAHSI's HAND-based Flood Inundation Mapping (FIM).
The local CLI submits jobs to the service instead of launching Docker. Inside
that container (`docker/handfim/`), a second Typer CLI (`entry.py`) drives the
actual FIM computation using NOAA/OWP's `inundation-mapping` tooling and the
`fimserve` package (vendored/patched under `docker/handfim/patches/`).

`execution_mode="fimserv-2026"` (SDK enum `FIMSERV_2026`) follows the legacy
worker/output path, passing `scenario --updated-legacy` to the container.
It selects the independent `/home/code/inundation-mapping-updated` checkout,
pinned in the Dockerfile to NOAA v4.8.14.0 / b4459b5d4dd71e67f84a5656d7109237e21903ed.
Original legacy stays on 9d39cb85. Both use the same downloaded hydrofabric;
the newer code replaces the faulty mosaic and also adds a ~3 cm depth cutoff,
so streaming parity may expose genuine scientific differences. Updated runs
retain ordinary COGs/scenarios.json and can be references for `/jobs/parity`.
`FIMBOX_PARITY_EXECUTION_MODE=fimserv-2026` selects it in the container parity
test and additionally requires zero grid shift. `tests/test_updated_legacy.py`
covers checkout routing, missing-code failure, CLI flag, and a real synthetic
FIMserv/new NOAA run inside the image. New upstream imports need geocube/fsspec.

`execution_mode="streaming-2026"` (SDK `STREAMING_2026`) follows the
streaming path (`HandFimJobOptions.streamed`, stream queue, S3 required,
max_procs 1) and passes `stream-scenario --updated`. `streamFIM.run_scenario`
accepts a `rule` (FloodRule: BranchPlan -> per-window classifier; default
`pinned_rule`); `BranchPlan.ratings` keeps ordered (feature_id, discharge,
discharge_cms, stage) rows. `docker/handfim/noaa_stream_rule.py` builds a rule
from the updated checkout's `__subset_hydroTable_to_forecast` and numba
`__go_fast_mapping` (0.03048 m minimum depth), so it matches `fimserv-2026`
exactly on HUC 03020201. Parity accepts `execution_mode` (streaming modes
only; appended to Celery args only when non-default). Container test:
`tests/test_updated_streaming.py` (compares with NOAA `inundate()`).
The NOAA loader registers the canonical `inundation` module name: Numba's
precompiled kernel cache imports that name when restoring its environment.
Container regression tests exercise cache reuse across fresh processes.

## User documentation

The Pixi host environment uses conda-forge Rasterio/PyArrow together to avoid
duplicate Arrow filesystem registration from Homebrew GDAL and PyArrow wheels.
IPython/ipyleaflet are included for host notebook and map regression tests.
A separate standalone `notebooks` Pixi environment (`pixi install -e notebooks`,
`pixi run -e notebooks jupyter lab`) serves `notebooks/dam-break`: JupyterLab,
geopandas, rasterio, matplotlib, contextily, pynhd, pygeohydro, dataretrieval,
and hsclient, plus an editable `fimbox`. It excludes the default feature, so
FastAPI/Celery and their `httpx==0.28.1` pin are absent. `pygeohydro` is
pinned `>=0.19` because the solver otherwise picks 0.14, which does not import
with current `async-retriever`.

- **`readme.md`** — Concise local quickstart and links to the focused guides.
- **`docker/api/README.md`** — Compose API/worker, authentication, output, and
  host/container testing.
- **`docker/handfim/README.md`** — Base image and container commands.
- **`sdk/README.md`** — SDK generation, package installation, and CLI usage.
- **`terraform/README.md`** — Google Cloud infrastructure setup and operation.
- **`notebooks/README.md`**, **`test-data/README.md`** — Cloud notebook and
  sample input guidance.

## Host-side CLI (`src/`)

- **`src/fimbox_cli.py`** — Handwritten Click CLI using generated SDK operation
  modules/models, not runtime OpenAPI parsing or handwritten HTTP routes.
  Commands: submit, jobs, status, cancel, session, logout, health. `submit
  --body` reads a scenario JSON array; omitting `--body` prompts for manual
  HAND-FIM reach inputs or a scenario JSON file.
  `submit --max-procs N` selects per-job concurrency. JSON submissions that
  omit it use HAND_FIM_MAX_PROCS (worker default 1); interactive submissions
  prompt with a default of 1.
  `fimbox`/`pixi run fimbox` are the installed console entry points.
  Defaults to `http://localhost:8000`.
  Discovers `/auth/config` via the SDK; missing OAuth configuration fails
  protected calls explicitly instead of using an anonymous client.
  Configuration includes `workspace_required`. `workspace create/open/show/forget`
  manages a separate saved workspace preference per API; `--workspace`/
  `FIMBOX_WORKSPACE` overrides it. No legacy history preference is auto-adopted.
  Submissions omit destinations; the workspace assigns unique per-job outputs.
  Authenticated session precedence: option/environment, OS keychain scoped to API URL,
  browser login via fimbox_login.begin_login. Displays the authorization link,
  polls for up to 10 minutes, and retrieves the token without copy/paste.
  Successful browser-login tokens are saved with keyring; logout and saved
  token HTTP 401 clear the entry. Only OS secure backends are accepted, no
  plaintext fallback; keychain errors are explicit. Tests mock the keychain.
  Browser-login errors become explicit CLI errors; no manual-token fallback.
  No plaintext credential files, Docker subprocesses, or API server imports.
  Help does not require a server. CLI rejects fields dropped by generated
  models and surfaces HTTP/transport/contract errors without retries.
  Workspace HTTP 422 rejections use the documented validation-error list
  shape so both the CLI and direct SDK callers can parse and report the error.
- **`src/fimbox_sdk/`** — Locally generated and gitignored; do not hand-edit or
  commit. Local openapi-python-client 0.28.0 generates Client/AuthenticatedClient,
  attrs models, sync/async operation modules, errors and response types for every endpoint.
  Module names derive from FastAPI operation IDs. Dependencies: httpx, attrs,
  python-dateutil, typing-extensions. No server imports.
- **`src/fimbox_login.py`** — Packaged handwritten browser-assisted SDK helper.
  `begin_login(Client)` returns an opaque BrowserLogin; display its public
  authorization_url, then `wait()` to retrieve a FIMBox session token once.
  Uses generated start/poll endpoints, HTTPS except loopback, no redirects,
  finite HTTP timeout, bounded polling/slow-down, and explicit sanitized errors.
  Never persists credentials; remote notebook kernels are supported.
- **`tests/test_fimbox_login.py`** — Mock-transport helper regressions for
  pending/authorized/denied/failed, slow-down, deadlines, invalid responses,
  origin/redirect restrictions, and credential-safe errors.
- **`sdk/openapi.json`**, **`sdk/generator.yaml`** — Captured API contract
  and local generator config. `pixi run sdk-generate` creates the ignored SDK
  directory from the spec. PNG content-type override selects the generator's
  binary parser for raster tiles; runtime responses remain image/png.
- **`sdk/generate.py`** — Local generation driver for pinned generator 0.28.
  Corrects its parsed optional-security flag before template rendering, so
  job operations accept Client or AuthenticatedClient without changing the
  captured spec or hand-editing generated files. Warnings/errors fail generation.
  Invoked automatically during package builds; `pixi run sdk-generate` remains
  available to regenerate after contract changes.
- **`sdk/build_backend.py`** — In-tree PEP 517 backend wrapping setuptools.
  Generates the SDK before wheel, editable, and source-distribution builds so
  `pixi install` and pip installs provide a ready-to-use CLI from a clean checkout.
  Uses the generator pinned in the isolated build requirements.
- **`pyproject.toml`**, **`MANIFEST.in`** — Installable `fimbox` distribution:
  packages the locally generated fimbox_sdk, fimbox_cli, and fimbox_login, with fimbox console
  entry point. Python 3.10+. Does not package server modules. Optional codegen dependency
  pins generator; spec/config included in source distribution.
- **`tests/test_fimbox_cli.py`** — SDK/CLI regression tests with mock HTTP,
  typed sync/async responses, source-spec parity, and submission through FastAPI.
- **`tests/test_sdk_packaging.py`** — Build-hook ordering, argument delegation,
  and explicit generation-failure regressions for SDK packaging.

## Cloud example notebook (`notebooks/`)

- **`notebooks/cloud_hand_fim.ipynb`** — User-run generated SDK example: HTTPS API
  configuration, SDK auth discovery and browser-assisted polling via fimbox_login,
  separate Connect cell that opens a workspace (or explicitly creates an empty
  child subprefix), workspace header on the authenticated client, typed direct submission,
  separate inline and test-JSON scenario cells feeding the submission cell,
  using AuthenticatedClient (no CLI subprocess) and bounded polling/resume.
  Setup reprocesses the kernel's site-package .pth files after editable install
  so SDK imports work without a kernel restart.
  No saved outputs or live cloud execution during validation.
- **`tests/test_cloud_notebook.py`** — Cell syntax/editable-import checks and
  mocked SDK/auth/submission/monitoring workflow.
- **`notebooks/dam-break/oroville_dam_break.ipynb`** — Oroville Dam emergency-spillway
  failure case study (Epic CAM-1764), built in stages; so far steps 1-2. Run with the
  `notebooks` Pixi environment (no `%pip`). **Targets streaming execution mode**: the coverage
  filter reads the prepared streaming dataset at `STREAMING_DATASET_URL` (default: the shared
  HydroShare resource `1edaa4d7b8e54fddb8e2ae4601dc78a9/.../parquet`, the same as
  `docker-compose.yml`'s `STREAM_INPUT_PREFIX`; a deployment may use another, so it is a
  visible setting). It reads `dataset-info.txt` (HAND-FIM version and the HUC-8 list), then
  each HUC-8's `reaches.parquet` (`feature_id` column) with `urllib` (no fsspec). HydroShare
  answers a missing path with HTTP 500, not 404, so HUC-8 membership comes from the list and
  download errors are raised. `pynhd` `NLDI().navigate_byloc` traces the downstream main stem
  from `DAM_LONLAT` (reach 24689339) with the distance rounded up to whole km and the last
  reach kept whole, so it covers *at least* `DOWNSTREAM_MILES` (default 40; ~42 miles / 90
  reaches). `pygeohydro` `WBD("huc8")` supplies watersheds and a midpoint join assigns HUC-8.
  Result for the default case: 44 of 90 reaches map, 46 drop (23% of the length). The streaming
  dataset is a strict subset of NOAA's `hydrotable.csv` (665 vs 687 reaches for 18020159): it
  omits lake/reservoir reaches (LakeID set), which here includes the dam reach and the first
  ~5 miles below it. NOAA's default-mode tables would map 51. Many reaches have no rating curve
  in either (63% of NWM reaches in 18020159) even though they exist in the NWM streams and
  catchment layers. Do not use pynhd's `comid_byloc`: it raises a CRS error on current NLDI
  responses (`navigate_byloc` works, and the helper turns that error into a readable one).
  There are no retries; rerun the cell if a USGS or HydroShare service times out. HyRiver
  would create `./cache` even when disabled, so the setup cell points `HYRIVER_CACHE_NAME` at
  the temp dir. Underscore-prefixed helpers follow the repo convention. The plot uses the USGS
  topo basemap because OpenStreetMap's tile server returns "Access blocked" images that
  contextily draws without raising. No saved outputs.
- **`notebooks/dam-break/list_hydroshare_files.py`** — Standalone script that lists every
  file in a HydroShare resource over S3 (default: the shared streaming dataset, 12,000+ files,
  where the web page and REST listing are slow). Follows hsclient's S3 docs
  (`docs/api/s3.md` and `docs/examples/hydroshare-s3-data-access.ipynb` on the hsclient GitHub):
  sign in with username/password, `hs.resource(id, validate=False)`, then
  `s3_list_objects(recursive=True, include_folders=False)`. One sorted path per line, saved by
  default to `notebooks/dam-break/files.txt` next to the script (`--output PATH` to change it,
  `--output -` for stdout; only written after a successful listing); count and errors go to
  stderr; `--folder` limits it. Credentials come from
  `HYDROSHARE_USERNAME`/`HYDROSHARE_PASSWORD` or a hidden prompt, and there is deliberately no
  password option. Anonymous S3 listing is denied, and OAuth tokens (including the FIMBox session
  token) do not work because hsclient exchanges a username and password for S3 keys. S3 support
  exists only in hsclient 1.2.0b2+ (1.1.9 has none), so `pixi.toml` pins `hsclient>=1.2.0b2`, which
  adds `s3fs`. The script checks for S3 support before asking for a password. It has been run
  against HydroShare with real credentials by the user (12,616 files in the streaming dataset) and
  against mocks. hsclient reports this resource's bucket as
  `hydroshare-403701-prod-cloud-native-resource`, not `resource` as in `cloud_hand_fim.ipynb`.
- **`tests/test_list_hydroshare_files.py`** — Argument, credential, sign-in, listing and exit-status
  tests. The listing tests run hsclient's real `Resource.s3_list_objects` against a fake S3
  filesystem that returns keys unsorted and distinguishes folders from files.
- **`tests/test_dam_break_notebook.py`** — Notebook structure checks (run anywhere) plus
  helper and end-to-end cell tests with pynhd, pygeohydro and urllib mocked (skipped outside the `notebooks`
  environment). Run: `PYTHONPATH=src pixi run -e notebooks python -m unittest tests.test_dam_break_notebook`.
- **`src/fimbox_map.py`** — Packaged optional `fimbox[map]` ipyleaflet helper.
  `output_map(client, paths)` uses generated `/outputs` info/tile SDK operations
  for S3 COG/TIFF or scenario manifest paths, without job IDs/results.
  The API uses current HydroShare session credentials cached independently of
  job credentials and authorizes within the active workspace via S3 permissions;
  retained manifest metadata allows maps to reopen after the 24-hour job TTL.
  Job-scoped endpoints permit workspace collaborators to read retained results.
  `job_map` is a saved-result compatibility wrapper.
  The cloud notebook builds editable legacy COG or streaming manifest paths from
  EXECUTION_MODE, the workspace, a submitted/resumed job ID, and scenario names,
  without a saved job result. Resume skips submission; parity inputs stay inside
  the workspace and new destinations are server-assigned.
  All SDK requests run in the notebook kernel;
  credentials never enter browser tile URLs. Raster selector prefers COGs,
  viewport requests cap at 64 tiles (coarsening zoom for large views), and a
  bounded 128-tile in-memory cache avoids repeat reads. Displays binary
  inundation imagery as image overlays; failures are visible and reloadable.
  Cloud notebook appends optional-dependency/map cells after monitoring.
- **`tests/test_raster_map.py`** — Auth/ownership/manifest restrictions, credential
  renewal, widget requests/cache, transparent PNGs, and real COG HTTP range reads
  using a local range-only server (no live HydroShare access).

## Schema (`src/schemas/`)

- **`src/schemas/hand_fim_schema.py`** — Pydantic v2 models defining the HAND-FIM
  request/response contract (mirrors `schema/schema.md` / `schema/schema.json`):
  - `Reach`: one streamflow estimate for a river reach (`HUC`, `ReachID`,
    `Streamflow` in cms).
  - `Scenario`: a named (`ScenarioID`) group of `Reach` entries that together
    produce one output GeoTIFF.
  - `ScenarioList`: top-level input payload — a list of `Scenario` objects.
  - `HandFimOutput` / `HandFimResult`: output metadata mapping each scenario
    to its `ScenarioID`.
  All models use `extra = "forbid"` for strict validation.
  Swagger reach examples use the sample HUC/reach pair `03020201` / `8780625`,
  not the former placeholder HUC `12345678`.
  Used by the API and worker to validate job inputs. The SDK models are
  generated separately from the API's OpenAPI schema.

## API and worker (`src/fimbox_api/`)

Adapted from the application in `CUAHSI/fimbox-api` at commit
`b6ddd220bd72c950cfa16a6f76bf3de3a54acd11`; the template's Terraform deployment
is adapted in `terraform/` for Cloud Run. OAuth/session/job-ownership behavior is adapted from the
`authentication` branch at `5da02c2171aca24ab69a0687be64b730e4d0272c`.

- **`src/fimbox_api/__init__.py`** — Package marker and template attribution.
- **`src/fimbox_api/reach_geometry.py`** — Fetches USGS NLDI NHDPlus COMID
  lines once per distinct input ReachID and writes per-scenario GeoJSON layers
  containing every requested reach, flow, lookup errors, and streaming missing
  status. Null geometry and job-log warnings preserve lookup failures.
- **`src/fimbox_api/config.py`** — Environment-based API/worker settings,
  Redis URLs, metadata TTL, visibility timeout, HAND-FIM runtime paths,
  S3-compatible endpoint/signing settings, and HydroShare OAuth configuration.
  OAuth credentials accept `API_CLIENT_ID` / `API_CLIENT_SECRET` aliases;
  `HYDROSHARE_CLIENT_*` takes precedence. Swagger publishes only the client ID;
  the secret is used by the server-side authorization-code exchange.
  The API Compose service loads root `.env` in raw mode to preserve literal
  credential characters; Compose 2.30+ is required.
  Missing OAuth credentials disable protected work; no anonymous local identity
  is issued. Partial credentials fail startup, with input values hidden.
  REQUIRE_HYDROSHARE_OUTPUT defaults false locally; Terraform sets it true for
  the API, which fails startup without OAuth credentials. All submissions derive
  their output bucket/prefix from the selected workspace regardless of this
  older deployment setting.
- **`src/fimbox_api/retrospective.py`** — `streamflow(reach_id, start, end)`
  reads hourly flows for one reach from the public NWM v3.0 retrospective Zarr
  (`chrtout.zarr` on `noaa-nwm-retrospective-3-0-pds`) with plain GETs and
  `zstandard`: a process-cached sorted `feature_id` index, then one
  672-hour x 30000-feature int32 chunk per 28 days (scale 0.01, missing
  -999900). `streamflows()` batches multiple reaches while reusing each shared
  feature chunk. Clips to 1979-02-01T01Z..2023-02-01T00Z, caps the single-reach
  route at 92 days, raises `RetrospectiveError`; tested in
  `tests/test_retrospective.py`.
- **`src/fimbox_api/historical_streamflow.py`** — Batched hourly source joining
  the v3 retrospective to public archived NWM analysis after its cutoff.
  Calls `archive_reader.read_hour` once per archive hour, logs indexed/range/
  missing hour counts, requests, bytes and elapsed time, and bounds
  per-process concurrency and lookup duration.
- **`src/fimbox_api/archive_reader.py`** — Selective reads of one NOAA
  `analysis_assim.channel_rt.tm00.conus` object per hour. Fetches the CIROH
  Kerchunk index first and range-reads only `feature_id`/`streamflow` chunks
  (own zarr v2 shuffle+zlib decoder; references must resolve to the exact NOAA
  URL). On index 404 it reads the NOAA object through `h5py` over a block-cached
  HTTPS range file. `RangeSource` enforces 206/`Content-Range`/length, ETag
  pinning, byte caps and deadlines; a 404 NOAA object yields `None`
  (`archive_hour_unavailable`). Tested in `tests/test_archive_reader.py`
  (HDF5 fixtures + mock range transport).
- **`src/fimbox_api/dataset_preparations.py`** — Authenticated input-dataset
  preparation submission and Redis run tracking. Stores a short-lived user
  session/run context, reserves the configured input dataset, queues a Celery
  coordinator, and tracks selected-HUC progress. It exposes no HydroShare
  tokens or S3 credentials to the browser or Celery task arguments.
- **`src/fimbox_api/ui.py`** — `/ui` router, excluded from OpenAPI so it is not
  part of the SDK contract:
  - `GET /ui` serves `static/ui/index.html`. `main.py` mounts `/ui/static`
    and adds CSP, nosniff, and no-referrer headers to `/ui*` responses.
  - JSON helpers for the page:
    - `/ui/config`: auth and streaming modes, plus the input dataset location
      and the NOAA `source_bucket`. The `/ui/preparations` submit/status/cancel
      endpoints were removed; the Celery tasks and `dataset_preparations.py`
      remain but nothing in the API submits them.
    - `/ui/examples`: `settings.examples_dir/*.json`; the API image copies
      `test-data` and sets `EXAMPLES_DIR`
    - `/ui/objects`: one-level S3 listing
    - `/ui/objects/preview`: the first 512 KiB of a text file
    - `/ui/objects/geojson`: complete GeoJSON feature collection, bounded to
      16 MiB, via the user's S3 permissions for on-demand result-map overlays
    - `/ui/objects/raster`: TIFF/COG first-band PNG preview, max 1024 pixels per
      side, sampled percentile grayscale stretch and transparent nodata. Uses a
      permission-scoped short-lived GET URL only inside the API; browser fetches
      PNG with auth. Shared file browser adds View alongside Download/Map.
    - `/ui/objects/parquet`: pyarrow schema, counts, and first rows (limit
      1-200) through a seekable ranged-GET reader with a 64 MiB read budget
    - `/ui/objects/download`: a 5-minute presigned GET URL
    - `/ui/streamflow/retrospective?reach_id=&start=&end=`: hourly NWM v3.0
      retrospective flows over whole UTC days via `retrospective.py`
      (`RetrospectiveError` → 400, HTTP/zstd errors → 502).
    - `POST /ui/streamflow/historical`: validated batched hourly flow samples
      across the NWM v3 retrospective and archived analysis products, with
      per-hour product labels and explicit unavailable archive hours.
  - Paths reject empty, `.`, and `..` segments. S3 errors map to 404, 403, or
    503.
  - Reads use the user's HydroShare S3 client, or `anonymous_s3_client()`
    (`storage.py`) inside an unsigned input dataset. In local mode without
    auth they return 409.
  - `static/ui/app.js` is plain JS that builds the DOM with `textContent`. It
    handles:
    - execution modes in UI-config order: streaming-2026 (browser default),
      streaming-2024, fimserv-2026, fimserv-2024. Unconfigured streaming modes
      are omitted, making fimserv-2026 the fallback browser default.
      API/CLI defaults remain unchanged.
    - Compare has its own main tab, separate from Results.
      Successful comparison submissions activate Results and open the new job.
    - device-flow popup sign-in
    - the S3 browser
    - the Reach Set builder and Scenarios to submit table/JSON editor, with
      NOAA/NWM flow selection available for manually entered ReachID/HUC8
      without opening the map, and a whole-reach-set map. The map
      shows EPA NHDPlus ArcGIS `export` tiles and one WBDLine export image per
      view (`hudigit <= 8`, with retries). The WBD HUC8 polygon layer is
      scale-limited, and tile bursts get intermittent 503s. a click calls
      NLDI `comid/position` and the WBD HUC8 query from the browser.
      `main.py`'s CSP allowlists these origins. The map only picks/highlights
      reaches; it never embeds streamflow controls. It displays the full reach
      set in blue, a clicked reach in red, and supports Add to reach set
      (duplicate ReachIDs rejected), per-row View on map, and Fit reach set.
      Geometry lookups are cached per workspace; edits/removals refresh the
      displayed set, errors are explicit, and stale responses are ignored.
      Scenario-wide streamflow
      selection loads NOAA NWPS analysis/forecast series fetched
      from the browser (ft³/s → m³/s, one `series` per request; forecasts may
      be empty) or retrospective date-range flows for every scenario reach.
      NWPS sources load automatically without a Load streamflow button;
      retrospective lookups retain the button for the chosen date range.
      A separate panel preserves the map view/highlight and uses one source
      selector and one exact shared UTC timestamp; applying updates all reach
      flows atomically and closes the selection panel on success. Metadata
      describes provenance, reach-level spatial
      resolution, time window, and actual returned UTC coverage/sample spacing;
      coverage summaries group reaches by identical sets of exact UTC sample
      timestamps, independent of flow values, with one reach list per sample set.
      source changes invalidate in-flight responses. The separate Reach Set
      builder is the shared input for scenario creation: users add HUC/reach
      rows once (HUC/ReachID only), then either add a single scenario with
      blank flows or open a group source lookup to build up to 240 timestep
      scenarios from exact UTC timestamps shared by every reach in the set
      (no interpolation). Historical NWM has no overall range cap and
      sequentially combines API requests of at most 24 samples, discarding
      results on failure or invalidation. Each
      generated scenario contains the full reach set, and the set remains
      available for additional scenarios.
      The reach list is a keyboard-focusable scrolling region capped at
      60vh; Add reach stays outside the scrolling region and scrolls the
      list to the newly added row without changing ordinary render scrolling.
      Successfully building timestep scenarios activates Scenarios to submit.
      Loading an example (including the initial default) replaces the reach
      set with its unique ReachIDs across all scenarios, retaining only
      HUC/ReachID, clearing the previous timestep lookup, and activating the
      Scenarios to submit tab.
      The Scenarios to submit section displays the resulting scenarios with
      editable per-reach flows and one Select streamflow action per scenario.
      Add one scenario is inside that tab, above the scrolling scenario list.
      The scenario list is a keyboard-focusable scrolling region capped at
      60vh, keeping job options outside the scrolling list.
      Scenarios (first and active by default), Map, and Streamflows (NWM)
      are keyboard-accessible tabs below the Reach Set builder. The streamflows tab
      automatically loads its source panel when selected, reusing it while
      the reach set is unchanged. Invalid reach-set guidance stays inside
      that tab and is replaced automatically when reach edits resolve it;
      scenario-wide flow selection is inside the
      Scenarios tab. Switching tabs preserves map and flow state. Leaflet
      sizing is refreshed when the map or parent Submit tab becomes visible.
      Submission rejects blank/nonfinite/negative flows. Source/date changes,
      workspace changes, closed panels, and changed/removed reach groups
      invalidate pending lookups and application controls.
    - mandatory create/open workspace gate, per-user/browser last-workspace
      restoration through the API, job submission and log polling; workspace
      switches clear results/maps and ignore stale in-flight responses. The
      jobs list preserves the API's newest-submitted-first history order.
    - Input dataset tab: an "About the input files" explanation (no preparation
      form), then
      two scrollable file browsers: the
      public NOAA source bucket (`storage.source_s3_client`, unsigned, only
      `hand_fim_*` prefixes via `ui.__s3_client`; `/ui/config` exposes
      `source_bucket`) and, below it, the prepared input dataset resource.
    - active workspace name and switch control in the top header; workspace
      creation/opening choices appear only when no workspace is active
    - remembered `{name,location}` workspace shortcuts in `localStorage` under
      `fimbox-workspaces:v1:<origin>:<user id>`, ordered most recently opened
      first and deduplicated by location. Switch workspace reveals the list
      plus create/open forms; every open revalidates storage access. Forget
      only removes the browser shortcut. The former S3 locations tab/pickers
      are removed; unvalidated legacy locations are not imported. The previous
      single active-workspace preference is retained and added to the list
      after successful restoration.
    - result views: README (safe markdown subset), parameters, files, and a
      Leaflet map over `/outputs/tiles` that fetches tiles with the bearer
      token. `createResultMap` caches one overlay per key and its
      `animate(frames)` player shows one scenario layer at a time
      (play/step/slider/delay), preloading the next frame at opacity 0 and
      waiting for its tiles. Over 12 scenarios, only the first is added
      up front. Separate titled controls list flood/difference rasters and
      reach GeoJSON outputs, which are registered as toggleable vector
      layers; all start off and load when enabled. Reach entries corresponding
      to visible scenario rasters are highlighted, including during animation.
      Reach-layer control labels use scenario IDs rather than object paths.
      The Files tab also maps GeoJSON and fits it to view. Retained result
      discovery lists scenario folders for nested streaming reach layers.
      Vector layers have
      reach tooltips and are not part of scenario animation.
    - a "Compare two results" form (`POST /jobs/compare`) that selects two
      successful jobs from the active workspace; comparison jobs show
      base/candidate links, a parity table with "Map diff", and diff layers
  - Tests are in `tests/test_ui.py`; browser-state regressions in
    `tests/ui_workspaces.test.cjs` run through Node's built-in test runner
    (also invoked by the Python UI suite when Node is available).
- **`src/fimbox_api/celery_app.py`** — JSON-only Celery configuration and
  task discovery, started-state tracking, late acknowledgement, and a
  single-process worker.
- **`src/fimbox_api/models.py`** — Job response models and request models
  reusing `src/schemas/hand_fim_schema.py`. Adds API-specific unique
  scenario ID, HUC-8, finite streamflow validation, per-job output bucket/prefix,
  and stored destination metadata.
  Submission destination fields default to null/empty so the API derives them
  from the active workspace and new job UUID. Workers still receive and validate
  explicit destinations; standalone worker tests can exercise temporary local
  output, but API callers cannot submit local jobs.
  HandFimJobOptions extends output options with optional positive max_procs,
  and an overwrite flag defaulting false, included alongside scenarios in the
  submission JSON body. Worker revalidates options before execution.
- **`src/fimbox_api/main.py`** — FastAPI app: `POST /jobs/hand-fim` accepts
  a JSON object containing scenarios and job options. All job routes
  require authenticated workspace access. OpenAPI requires OAuth, without an
  anonymous security alternative. Provides workspace job listing,
  with JobList/JobSummary objects containing job ID/status, submitter, type,
  submitted time, and execution_state_known (not plain ID
  strings), sharing status normalization with individual job polling,
  byte-offset worker-log polling, queued-job cancellation, public health, and
  explicit storage/queue errors.
  Raster info/PNG routes select only successful workspace job manifest entries,
  require retained S3 keys, validate tile coordinates, and return no-store data.
  Login-response middleware prevents caching/referrer leakage for device routes
  and OAuth callbacks, including error and validation responses.
  `POST /jobs/parity` (ParityJobRequest: legacy bucket/prefix plus a distinct
  workspace-derived output destination) queues `hand_fim_parity`; it requires streaming config
  and authentication, uses STREAM_QUEUE, and releases credentials/tracking if
  enqueueing fails. `POST /jobs/compare` (CompareJobRequest: base and
  candidate workspace-relative locations) queues `hand_fim_compare` on the
  default queue. Both input prefixes must stay inside the active workspace.
  Only submitters with trusted live ownership/workspace associations may cancel.
- **`src/fimbox_api/parity.py`** — `compare_scenario_outputs`: windowed
  wet-cell diff of a legacy raster (or a list of base tiles, unioned; the
  first defines the grid) against the union of streaming tiles on
  the legacy grid over both extents. Writes a 0/1/2 (equal/legacy-only/
  streaming-only) diff GeoTIFF and returns counts plus up to 10 sample
  coordinates. A whole-pixel offset (rounded flooded-cell centroid delta,
  at most MAX_GRID_SHIFT=2 px) is realigned when it reduces differences and
  reported as grid_shift_rows/columns plus unaligned_different_cells; the
  grid is padded by that limit so shifted cells can't fall off the edge. Shared by the parity task and `tests/test_scenario_parity.py`.
  Evidence for the downloaded HUC 03020201 / reach 8780625 / 7 m3/s case is in
  [`docs/legacy-output-offset-evidence.md`](../docs/legacy-output-offset-evidence.md):
  identical legacy/streaming arrays, but legacy is 10 m grid-north. Independent
  NOAA branch 0 REM/catchment/rating reconstruction matches streaming exactly
  (0 differences), versus 486 for legacy without realignment. Follow-up
  reproduction locates the defect in pinned NOAA `overlapping_inundation.py`:
  the 30x30 partition map-coordinate round trip produces row offsets
  3905.999999999977 / 4339.999999999977; `merge_data` writes these float windows,
  landing one row north although reads sample the intended rows. An isolated
  run of the pinned window methods plus Rasterio writes reproduces the
  downloaded legacy mask AND transform; nearest-integer destination windows
  restore the streaming transform. No production patch or historical-job
  intermediate trace yet; do not apply a blanket one-row output shift.
  `tools/visualize_legacy_offset.py` plus `tools/legacy_offset_report.html`
  generate a self-contained offline visual report for this specific case:
  actual NOAA source REM/catchment crop, independently reconstructed flooding
  from documented rating brackets, native-grid output overlays, difference
  colors, zoom/pan, pixel inspector, and an explicitly demonstrative one-row
  legacy shift toggle. Generated local report:
  `res_download/parity/legacy-offset-report.html` (not committed). Generation
  needs NumPy/Rasterio and public NOAA access; viewing needs only a browser.
  Tests: `tests/test_offset_visualization.py` (source rule, native placement,
  grid rejection, safe JSON embedding). `tests/test_legacy_mosaic_offset.py`
  runs the real pinned `OverlapWindowMerge.merge_rasters` on a sparse branch 0
  marker raster, intercepts `write_band`, and asserts the call at
  `merge_data` L437 uses row_off just below 3906 (3905.999999999971 in-image),
  moving native row 4281 to 4280; rounding that window keeps row 4281. It skips
  unless `overlapping_inundation` imports; run it in `cuahsi/handfim` with
  `PYTHONPATH=/home/code/inundation-mapping/tools` (command in evidence doc).
  NOAA deleted `overlapping_inundation.py` in v4.8.14.0 (PR #1650, 2025-10-10);
  latest `dev` mosaics with `rasterio.merge.merge(method="max")`, which placed
  the marker test case correctly. The defect is specific to the pinned commit;
  rerun parity before moving the NOAA pin.
- **`src/fimbox_api/rasters.py`** — rio-tiler/rasterio metadata and 256px
  Web Mercator window/overview reads. Request-scoped credentials configure
  signed S3 range reads with directory listing disabled. Binary flood=1 is blue,
  dry=0/nodata transparent; out-of-bounds tiles are transparent. Read failures
  are sanitized HTTP 502 errors, never returned as blank success tiles.
  `docker/api/Dockerfile` installs native libexpat1 for rasterio in the slim
  Python image and smoke-tests raster imports during the build; the HAND-FIM
  worker base already supplies the library through GDAL.
- **`src/fimbox_api/tasks.py`** — Real HAND-FIM Celery task. `hand_fim_parity`
  reads a legacy run's `scenarios.json`, verifies its `<ScenarioID>.cog` files
  and parity output conflicts, calls the streaming `hand_fim` path in-process,
  downloads legacy/tile COGs to a temp dir, diffs them, uploads
  `parity/<ScenarioID>.diff.tif` and `parity/report.json`, and returns the
  streaming result with `parity` entries (mismatches don't fail the job).
  `hand_fim_compare` diffs the ScenarioIDs shared by two retained results
  (each `<sid>/manifest.json` tiles or `<sid>.cog`) without rerunning HAND-FIM,
  writes the same parity files, and returns `parity` (legacy_* = base,
  streaming_* = candidate) plus `compared` locations/skipped scenarios.
  The main task revalidates input,
  substitutes safe job-specific internal scenario names, writes the scenario
  JSON, invokes the existing container `scenario` CLI in a subprocess, verifies
  every COG exists, recursively uploads all files from the job-specific
  `/home/output/scenarios/<job_id>/` directory with unchanged relative filenames
  under `<prefix>/`; conflicting keys fail before uploads unless overwrite is
  enabled. It streams subprocess output to expiring Redis job logs and returns a
  file manifest plus scenario IDs.
  Both legacy and streaming modes upload the validated input array as
  `<prefix>/scenarios.json` with application/json content type and a `files`
  entry. It follows the output overwrite policy; streaming checks for conflicts
  before computation and rolls back published manifests if that upload fails.
  Both publish reach GeoJSON and include it in `files`; legacy uses
  `<ScenarioID>.reaches.geojson`, while streaming uses
  `<ScenarioID>/<ScenarioID>.reaches.geojson` next to the scenario manifest.
  Streaming checks conflicts before computation and records skipped reaches.
  A generated `README.md` accompanies the JSON in both modes and is listed in
  `files`, with output interpretation, UTC worker start time/job ID, effective
  process limit, mode/overwrite, counts, streaming source/tile size when relevant,
  and credential-free CLI rerun/map examples. README conflicts and upload errors
  use the same failure/overwrite behavior as the scenario JSON.
  Uploads exclude watershed caches and other jobs. A finally block removes the
  job input directory (including TMPDIR), flow files, referenced flood_<HUC>
  download/intermediate trees, and final job output directory on success/failure.
  Cleanup attempts every path and reports failures explicitly; symlink targets
  are not followed. Only one worker may use a shared filesystem.
  Without a bucket, skips credentials/S3 and retains metadata only.
  All results have local_output_dir=null; S3 artifacts survive cleanup.
  Compose preserves the existing FIMBOX_OUTPUT_DIR bind configuration
  (default ./data/output relative to the repository root); only the worker mounts it.
- **`src/fimbox_api/storage.py`** — Shared S3 client configuration and safe
  prefix-relative object-key construction using job-specific temporary credentials. Submissions
  exchange the user's HydroShare access token through
  `/hsapi/user/service/accounts/s3/` (`{"expiry": <days>}`), store the returned
  access/secret/expiry only in Redis, and use them for uploads at
  `https://s3.hydroshare.org`. No static AWS credential fallback. Credential
  failure prevents enqueue.
- **`src/fimbox_api/job_logs.py`** — Redis-backed append, clear, and byte-offset
  reads for expiring worker logs exposed by `GET /jobs/{job_id}/logs`.
- **`src/fimbox_api/job_timing.py`** — Redis hash `jobs:timing:<id>` with
  `started_at`/`finished_at`, using the result TTL. `HistoryTask` records it for every
  task, copies it into S3 history records, and `get_job_status` returns it
  (except for queued jobs). The UI derives execution/elapsed time from it.
- **`src/fimbox_api/job_resources.py`** — Samples cgroup memory usage while a
  worker task runs; `HistoryTask` includes the sampled peak worker-container
  memory in successful job results when the metric is available.
- **`src/fimbox_api/workspaces.py`** — Authenticated create/open routes,
  bounded versioned descriptor validation, required `X-FIMBox-Workspace`
  selection, current-user S3 authorization, empty HydroShare contents subprefix
  creation with conditional descriptor writes, output path confinement, and
  Redis-backed trusted live-job/workspace associations. No FIMBox membership
  registry; permissions come from HydroShare/S3.
- **`src/fimbox_api/history.py`** — Mandatory workspace job metadata.
  Queued records are written
  before enqueue; `HistoryTask` wraps all three worker tasks to retain started
  and terminal snapshots plus terminal logs. Non-secret `history_archive` task
  kwargs preserve existing positional arguments. Records contain original
  request, optional display name, user/job/type, UTC timestamps, result/error;
  duplicate display names are allowed and immutable job IDs remain unique; no
  tokens/credentials. Post-submission name edits are stored in a separate
  per-job `display-name.json` override so worker snapshots cannot revert them.
  Per-job `jobs/<id>/record.json`, `worker.log`, and `outputs/` paths avoid
  shared-index races. Version-2 records retain submitter/workspace identity.
  Main job list/status/log/raster endpoints read archives after Redis
  expiry; `/jobs/{id}/archive` exposes inputs. Reads verify workspace/job identity,
  paginate S3 listing, limit records to 32 MiB, and retain byte-offset UTF-8
  log reads. Legacy personal archives are untouched; export/import and shared
  Clear history are not exposed. Failures are explicit.
  No automatic backfill or S3 TTL; lifecycle rules still
  apply. Abrupt worker loss may leave the last running snapshot.
  UI remembers and reopens the workspace per account/browser; CLI preferences
  are separate. Collaborators use their own storage credentials for every
  read, including rasters. `execution_state_known: false` marks nonterminal
  snapshots when live execution cannot be confirmed.
  Tests: `tests/test_job_history.py`, related CLI cases.
- **`src/fimbox_api/auth.py`** — HydroShare authorization-code exchange,
  verified user-info identity, Redis-backed opaque sessions with expiry,
  single-use browser-bound OAuth state, and per-user job ownership/tracking.
  Provider tokens stay in Redis. No prototype mock-token or client-supplied
  identity fallback when authentication is configured; bearer authentication
  uses the real supplied token. Missing OAuth configuration returns 503 for
  protected calls; the old anonymous local identity is never issued.
  OAuth failures report the token-exchange/user-info stage, HTTP status, and
  allowlisted OAuth error codes without exposing provider bodies or tokens.
- **`src/fimbox_api/auth_routes.py`** — Browser login/callback, PKCE form-token
  exchange for Swagger, authenticated session info, and local session logout.
  Public `/auth/config` advertises authentication_enabled and workspace_required;
  protected requests without OAuth configuration return 503. Auth routes are excluded from the live FastAPI OpenAPI
  schema and `/docs`; their captured `sdk/openapi.json` definitions remain for
  the generated CLI auth client. HydroShare S3 submissions require configured
  authentication.
- **`src/fimbox_api/device_auth.py`** — SDK login transactions with ten-minute
  TTLs, separate public browser code/private hashed polling secret, start/poll
  rate limits, explicit browser CSRF confirmation, OAuth-state-bound completion,
  and Redis WATCH/MULTI one-time token consumption preserving TTL. SDK start/poll
  endpoints are captured in the SDK spec but excluded from live OpenAPI.
  Device callbacks show HTML without credentials; legacy callbacks return JSON.
- **`tests/test_fimbox_api.py`** — Focused `unittest` coverage for API
  validation/queueing, status, removed output routes, cancellation, worker command
  construction, identifier isolation, missing/stale outputs, and failures.
  The FIM computation subprocess is mocked; these tests do not download data.
- **`tests/test_fimbox_auth.py`** — OAuth/state/replay, provider failure,
  session expiry/logout, route authentication, PKCE, ownership, and device
  login tests (secret/state/CSRF binding, expiry, rate limits, atomic retry/replay,
  generated-SDK end-to-end handoff, and captured auth contract parity).
- **`tests/test_run_fim_cleanup.py`** — Host-runnable tests loading the patched
  mapping wrapper with mocked scientific computation. Cover repeated-run scratch
  cleanup, preserving HUC caches/sibling outputs, and rejecting unsafe paths.
- **`tests/test_container_scenario.py`** — Container-only regression tests
  that load the real `entry.py` and mock computation/downloads to prove that
  future failures and missing HUC rasters propagate. Skipped on the host.

## Google Cloud Terraform (`terraform/`)

Adapted from CUAHSI/fimbox-api b6ddd220bd72c950cfa16a6f76bf3de3a54acd11.
Provisions Cloud Run API and google-beta worker pool with separate images,
private VPC/PSA Memorystore (DB0 broker, DB1 results, DB2 sessions/ownership/S3
credentials), Artifact Registry, runtime service accounts and scoped IAM.
Secret Manager OAuth versions may be populated externally (null inputs, pinned
oauth_secret_version), or managed using sensitive hydroshare_client_id/secret
tfvars inputs (values enter state, API pins created versions).
Preparation always writes to the configured input dataset location
(`STREAM_INPUT_BUCKET`/`STREAM_INPUT_PREFIX`), independent of HAND-FIM
workspaces. Preparation is queued through the existing Celery broker and
worker pool for both local Compose and Cloud Run deployments. The coordinator
discovers NOAA HAND-FIM HUC coverage, validates a requested set or all HUCs,
and queues bounded batches. Workers load the session from Redis and use the
HydroShare S3 credential helper. No S3 key/secret is injected into Terraform or
task arguments. Per-HUC tasks publish `huc.parquet` last; root
`dataset-info.txt` keeps stable coverage metadata and
`preparations/<job-id>.json` stores immutable run provenance. Redis run status
expires after seven days.
s3_endpoint_url configures API signing and worker uploads together; it must
accept HydroShare-issued credentials. Only the API has
OAuth secret access. API policy always requires HydroShare authentication and
S3 destination; no shared local output mount is deployed.

`deploy_services=false` bootstraps registry/network/Redis/secrets before images
and secret versions exist. API min/max instances, request concurrency, and HTTP
timeout are wired through api_min_instances/api_max_instances/api_concurrency/
api_timeout_seconds (defaults 0/5/80/60).
Enable afterwards. The initial invalid public origin
must be replaced with api_url and applied before registering OAuth redirects.
Worker scratch/cache storage is ephemeral and consumes its memory budget
(default 4 CPU/16Gi); this deployment needs workload-specific capacity checks.
No Filestore, durable metadata archive, or queue autoscaler is supplied.
`terraform/build_push_images.sh TAG` reads registry_url from applied state,
checks tools/Docker, configures gcloud's credential helper, builds both
Linux/amd64 images and pushes them. Prints tfvars image assignments only after
both uploads; never edits configuration or applies infrastructure.
`tests/test_build_push_images.sh` validates it with exported Bash command mocks,
including failures and invocation outside the repository; no real uploads.
`terraform/tests/deployment.tftest.hcl` uses mock providers (Terraform 1.7+) for
bootstrap/auth/S3/secret/image wiring; no actual Google resources are created.

Deployment assets live in `docker/api/`: a slim API Dockerfile, a worker
Dockerfile extending `cuahsi/handfim:latest`, a role-based entrypoint, and pinned
requirements. Root `docker-compose.yml` runs API/worker/Redis; its project
name remains `api` to preserve existing containers and Redis sessions after
consolidation. Both API (read-only) and worker mount data/output by default.
The base HAND-FIM image is built separately from docker/handfim; Compose
contains only API, worker, and Redis.
Redis is not exposed to the host.
The worker runs `/home/entry.py` directly without a Docker socket. Keep a
single worker per shared watershed cache. `pixi run api` runs FastAPI only.

## Container-side code (`docker/handfim/`)

- **`docker/handfim/entry.py`** — The Typer CLI that runs *inside* the
  `cuahsi/handfim` Docker container (invoked by the Celery worker's
  scenario subprocess). Commands:
  - `reachfim` — Generates FIM for one or more explicit reach IDs + flow rates.
    Downloads HUC data if needed (`__download_huc_fim`), writes a
    `feature_id,discharge` CSV per reach (`__write_flow_input_file`), runs FIM
    generation in parallel via `ProcessPoolExecutor` (`__compute_fim_scenario`
    → `runFIM.runfim`), reorganizes outputs per reach, cleans rasters, and
    converts to Cloud-Optimized GeoTIFF (COG). One output per reach (not
    merged). Available directly in the container, not through the job API.
  - `scenario` — Generates one FIM GeoTIFF per scenario defined in a JSON file
    matching `schema/schema.json` (`__load_scenarios` does light-weight
    structural validation without a pydantic dependency in the image).
    Reaches are grouped by `(ScenarioID, HUC)`; reaches sharing a HUC within a
    scenario are combined into one flow-rate file (`__write_flow_input_file`
    already supports multiple reaches per file) so the existing mosaic
    process yields a single combined raster for them. If a scenario spans
    multiple HUCs, each HUC group is computed separately and the resulting
    per-HUC rasters are cleaned (`__clean_fim_geotiff`) and then combined into
    one final raster per scenario via `rasterio.merge.merge`. Outputs are
    written to `/home/output/scenarios/[<subdir>/]<ScenarioID>.tif` and
    converted to COG. Scenario computation futures are explicitly resolved so
    errors propagate; missing per-HUC rasters fail the command rather than
    silently returning partial success. Per-HUC output rasters are located
    with a recursive
    glob (`{huc}_inundation/**/{label}*_inundation.tif`) rather than assuming
    a fixed nesting depth, and explicitly exclude the sibling `*_depth.tif`
    file (both share the `{label}` prefix) — this avoids picking the wrong
    file and avoids "no output raster found" false negatives if `runFIM.py`'s
    output layout ever changes.
    Successful single-HUC runs remove the intermediate label directory even
    after moving its raster into the final scenario directory; cleanup errors
    propagate rather than leaving silent scratch-file buildup.
  - `clean` — Standalone command to clean previously generated FIM GeoTIFFs.
  - Helper internals: `__crop_data` (crop raster to nonzero bounding box),
    `__clean_fim_geotiff` (binarize FIM raster: >0 → 1, else NaN, then crop),
    `__clean_fims` (apply cleaning to every `*.tif` under a directory),
    `__convert_to_cog` (batch `gdal_translate` to COG format), and
    `__load_scenarios` (parse + validate a scenario JSON file for the
    `scenario` command).

- **`docker/handfim/patches/runFIM.py`** — Patched replacement for fimserve's
  `runFIM` module. `runfim()` shells out to NOAA/OWP's
  `inundate_mosaic_wrapper.py` (from the `inundation-mapping` repo) for a given
  HUC + discharge CSV, optionally producing a depth raster, then moves outputs
  into a per-run `label` subdirectory (added to support parallel runs of the
  same HUC without mosaic outputs colliding — see inline comment dated 06/21/25).
  Nonzero mapping subprocess exits raise `CalledProcessError` so the original
  computation failure propagates through scenario futures.
  Before computing, clears this run's `temp/` and matching inundation/depth
  rasters from previous attempts. Preserves downloaded HUC data, sibling labels,
  and final scenario outputs; rejects traversal labels and symlink output
  directories before cleanup.
  `runOWPHANDFIM()` is a simpler wrapper that globs discharge CSVs
  for a HUC and calls `runfim` for each. This patched file is applied via
  `COPY patches/runFIM.py /home/code/FIMServ/src/fimserve/runFIM.py` in the
  Dockerfile (this `COPY` line was previously commented out, silently
  leaving the image running upstream FIMServ's unpatched `runFIM.py` the
  whole time our streaming/`-v`/`stdbuf` fixes were "in place" — now fixed).
  **Important**: the upstream FIMServ `runfim()` (from
  `CUAHSI/FIMserv@mods-for-docker-execution`, which is what actually gets
  `pip install -e .`'d before this `COPY` runs) has a *different positional
  parameter order* than our patched file — upstream is
  `(code_dir, output_dir, HUC_code, data_dir, depth=False, label="")` (depth
  5th, label 6th), while ours is `(..., label="", depth=False)` (label 5th,
  depth 6th). `entry.py`'s `__generate_fim` previously called
  `runFIM.runfim(..., label)` positionally, which happened to bind `label`
  to the *upstream* signature's `depth` parameter whenever the patch wasn't
  applied — a non-empty label string is truthy, silently turning on depth
  raster generation and leaving `label` defaulted to `""` (output landing
  directly in `{HUC_code}_inundation/` instead of a per-job subdirectory).
  Fixed by always calling with `label=label` (a keyword argument), which
  binds correctly regardless of which signature is actually in effect.

- **`docker/handfim/patches/fimserve__init__.py`** — Patched `fimserve/__init__.py`.
  Most of the original package's exports (streamflow retrieval, plotting,
  statistics, FIM evaluation, subsetting, surrogate-model enhancement, etc.) are
  commented out; only `DownloadHUC8` (data download) and `runOWPHANDFIM` (patched
  above) are actively exported. Indicates this is a trimmed-down fimserve build
  used only for the core HAND-FIM download + compute path.

- **`docker/handfim/compute_rating_increments.py`** — Typer CLI + library used
  by `entry.py` for rating-curve interpolation:
  - `interpolate_y` — generic 1D linear interpolation between two DataFrame
    columns (returns `-9999` if `x_value` is out of range).
  - `__load_rating_curve` — loads `hydroTable_0.csv` for a HUC/reach from the
    expected FIM output directory structure (`output/flood_<huc>/<huc>/branches/0`).
  - `get_stage` (CLI: `get_stage`) — flow (cms) → stage (m) via rating curve;
    used by `entry.py`'s `reachfim` command to derive output labels.
  - `get_flow` (CLI: `get_flow`) — stage (m) → flow (cms) via rating curve.
  - `compute_rating_increments` (CLI: `get_rating_increments`) — generates a
    list of (stage, flow) pairs at fixed stage increments across a reach's
    rating-curve range. No longer used by `entry.py` since the
    `reachfim_interval` command was removed; still available as a standalone
    CLI command.

## Streaming HAND-FIM (opt-in `execution_mode="streaming-2024"`)

Targets a 4 GiB Cloud Run worker with no scratch storage: inputs are
range-read from a prepared cloud-optimized hydrofabric on S3 and outputs are
uploaded tile by tile.

- **`docker/handfim/prepare_streaming_dataset.py`** — Offline tool (not run per
  request): `prepare_huc` converts a downloaded `flood_<huc>/<huc>` directory
  into `dataset.parquet`, `hucs/<huc>/huc.parquet` (written last; `rem`/`catchments`
  are NOAA https raster URLs, no rasters are copied; `stream_storage.raster_path`
  maps them to `/vsicurl/` and only trusts the NOAA host), and `reaches.parquet` (one Snappy Parquet file per HUC, sorted by
  feature ID in 64-reach row groups) with HydroID ratings
  (lake rows dropped) and the COG blocks each reach occupies. `download_huc`
  (run first by the CLI) fetches only catchments/hydroTable CSV inputs from the public
  `ciroh-owp-hand-fim` bucket (us-east-2, unsigned, `hand_fim_<version>/`)
  unless branch 0 catchments already exist; `.part` files make it resumable.
  Ratings are grouped by (HydroID, feature_id); shared HydroIDs retain optional
  `row_order` arrays. `streamFIM.plan_huc` merges requested features' rows in
  source order and uses the first matching row's forecast, as NOAA does.
  HUC 03030002 branch 0 contains HydroID 11690624 mapped to three features;
  this is supported, not rejected as an ambiguous mapping.
  Dataset version 3 uses Parquet-only metadata and reach indexes. Dataset
  metadata is a single row (`format`, `version`, `block_size`, `fim_version`).
- **`docker/handfim/prepare_streaming_collection.py`** — Reusable dataset
  preparation helpers called by Celery worker tasks. Lists HUCs under a NOAA
  FIM version, validates either a requested HUC set or all HUCs, prepares each
  in temporary storage, validates or writes root Parquet metadata, and uploads
  HUC outputs to the configured S3 resource with the completion marker last. Each selected HUC's
  existing `hucs/<huc>/` objects are deleted just before upload (never skipped); `dataset-info.txt` keeps
  stable source/version/coverage metadata, while each
  `preparations/<job-id>.json` records run selection, submitter, and
  submission time. Celery tasks load the user's session from Redis and obtain
  HydroShare S3 credentials through `storage.output_s3_client()`.
  HUC metadata has one row per branch: common `huc`, `crs`, six-coefficient
  float64 `transform`, reference `width`/`height`, `block_size`; branch columns
  `branch`, `rem`, `catchments`, `row_off`, `col_off`, `branch_width`/`branch_height`.
  IDs are strings, dimensions/offsets int64, version/block size int32.
  The reader reconstructs the planning dictionary via `read_index_parquet` and,
  for `reaches.parquet`, `read_reaches_parquet` (row-group pruning on feature ID;
  `stream_storage.RangedObject` serves ranged S3 reads; older per-reach
  `reaches/<id>.parquet` files remain readable). `prepare_streaming_collection`
  uploads HUC files with a thread pool (`UPLOAD_WORKERS`). The reaches
  table has one row per branch/HydroID, string `huc`/`feature_id`/`branch`,
  int64 `hydroid`, float64-list `discharge_cms`/`stage`, nullable int64-list
  `row_order`, and `blocks` (lists of int32 row/column pairs, union per reach
  and branch). All tables use Snappy compression for viewer compatibility;
  existing Zstandard files remain readable by the worker (no schema/version change).
  COG rasters are unchanged.
  JSON prepared metadata and older dataset versions are not supported.
  Preparation requires a new output root when migrating (rejects `dataset.json`
  and incompatible Parquet roots). Job-output scenario manifests stay JSON.
  PyArrow is an explicit HAND-FIM and test dependency; rebuild images for version 3.
- HydroShare upload compatibility: the HydroShare S3 gateway was observed
  storing AWS chunked-upload framing in uploaded indexes and COGs. Recent
  external AWS CLI uploads must set
  `AWS_REQUEST_CHECKSUM_CALCULATION=when_required`; affected datasets need
  re-uploading from the original local files. The API/worker boto3 1.35.99
  pin predates the new optional checksum defaults (and does not accept the
  `request_checksum_calculation` Config option).
- **`docker/handfim/patches/streamFIM.py`** — Copied into fimserve. Pure
  science/tiling: `read_index_parquet` decodes metadata and reach tables into the planning
  representation; `plan_huc` (first discharge per feature, stage
  interpolation), `schedule_tiles` (fixed tile_size windows on each HUC's native
  grid), `compute_tile` (reads only scheduled blocks, `stage > rem`, max across
  branches), `encode_tile` (float32 1/NaN COG), `run_scenario` (returns the
  manifest). I/O is injected as callables. Dry scenarios retain one all-nodata
  tile on the first evaluated window's grid, allowing blank animation frames
  in both streaming modes. No source blocks still fails explicitly.
  Output tiles are cropped to flooded-cell extents before encoding; transforms,
  dimensions and manifest bounds reflect the crop, so map fitting excludes
  dry padding. Filename row/column still refers to the processing window.
- **`docker/handfim/stream_storage.py`** — Container S3 glue for the
  `entry.py stream-scenario` command: `StreamConfig.from_env` (FIMBOX_STREAM_*,
  FIMBOX_S3_*, AWS_*), boto3 index reads, GDAL `s3://` range reads, per-tile
  `put_object`, local `<sid>.manifest.json`.
  Invalid index Parquet reports the full S3 object location and upload remediation
  without including object contents; bounded reads enforce the index size limit.
  `run_streaming(rule=...)` forwards an optional flood rule to `run_scenario`.
- **`docker/handfim/noaa_stream_rule.py`** — `streaming-2026` flood rule:
  `load_inundation` imports only the updated NOAA `tools/inundation.py`
  (RuntimeError "rebuild the HAND-FIM image" if absent); `updated_rule` turns
  BranchPlan ratings into NOAA hydro-table/forecast frames and classifies
  windows with NOAA's kernel (copies inputs; kernel mutates in place).
- Modes are now `fimserv-2024`, `fimserv-2026`, `streaming-2024`, and
  `streaming-2026`; old names are deliberately rejected, including stored result
  validation. No compatibility aliases/history migration. Default HAND-FIM mode
  is `fimserv-2024`; parity defaults to `streaming-2024`.
- API: `models.HandFimJobOptions.execution_mode` (streaming requires S3 output
  and one process); `config` STREAM_* settings; `storage.job_s3_environment`
  (credentials for the subprocess environment, rejects near-expiry);
  `tasks.__hand_fim_streaming` (stable tiles
  `<prefix>/<sid>/<huc>/<row>_<col>.cog`; no run ID in paths; validates
  manifests, publishes `<prefix>/<sid>/manifest.json` last with an internal
  publication ID for conditional manifest rollback; overwrites are non-atomic
  and failed runs retain tiles; concurrent writes to a scenario prefix are
  unsupported; removes replaced-only tiles, including older run-scoped layouts);
  `main` routes
  `/jobs/{id}/scenarios/{i}/info|tiles/...` compositing with
  `rasters.scenario_tile` (union, `STREAM_DISPLAY_MAX_TILES` cap).
  Manifest tile validation accepts COGs within the scenario directory for
  both stable and older run-scoped paths (not only the old `attempts/` layout).
  Legacy
  Celery args are unchanged; streaming appends `"streaming"` and can route to
  `STREAM_QUEUE`. `src/fimbox_map.py` lists streamed scenarios, sets the map's
  minimum zoom from scenario metadata, and refreshes on bounds/zoom changes.
  An Auto-zoom checkbox (on by default, beside Reload tiles in a top HBox)
  gates fitting and minimum-zoom
  enforcement; disabling it preserves the viewport on selection/reload,
  while the tile-request minimum-zoom guard remains active.
  The cloud notebook reloads this helper in its map cell for existing kernels.
  The CLI has
  `--execution-mode`.
- Terraform: `stream_input_*` variables and optional `stream_worker` pool
  consuming the streaming queue. The standard worker pool handles preparation
  tasks through the same Celery broker as local deployments. The configured input
  prefix can be initialized as a workspace by conditionally creating its
  descriptor without replacing existing dataset objects.
- Tests: `tests/test_streaming_fim.py` (NOAA-reference equality, tile-size
  invariance, range-only HTTP reads) and `tests/test_streaming_api.py`.
- **`tests/test_prepare_streaming_collection.py`** — HUC sharding, completion
  marker ordering/resume, HUC-set validation, dataset-version conflict, and
  provenance persistence for the Celery preparation tasks.
- **`tests/test_dataset_preparations.py`** — Authenticated submit, destination
  reservation, secret-safe run models, owner-scoped status, and HUC/task counts.
- **`tests/test_scenario_parity.py`** — Fast raster-diff regressions plus an
  opt-in real legacy/streaming scenario comparison (`FIMBOX_RUN_PARITY=1` in
  the HAND-FIM image). Runs the checkout's legacy scenario command, prepares
  streaming COGs from the same raw HUC cache, and executes streaming science
  with local storage callbacks (no mocked computation or S3 credentials).
  Compares wet-cell masks window-by-window on the legacy grid over both
  extents; any difference or missing streaming reach fails. Unique run outputs
  retain JSON counts/sample coordinates, manifests, tiles, and categorized
  difference GeoTIFFs. `FIMBOX_PARITY_SCENARIOS` selects inputs, defaulting to
  `test-data/multiple_scenarios.json`; commands are in the HAND-FIM guide.
  The diff function lives in `src/fimbox_api/parity.py`; the test adds `src`
  to `sys.path` so it still runs directly in the container.
- **`tests/test_parity_api.py`** — Parity request validation, worker (mocked
  S3/streaming, real raster diff on synthetic COGs), and endpoint queuing.
- **`tests/test_compare_api.py`** — Two-result comparison: request validation,
  multi-tile base diff, worker (mocked S3, legacy/streaming either side),
  endpoint queuing/rollback, and the diff tile colormap.
- Not yet validated against a live HydroShare dataset or on Cloud Run.

## Known gaps / things to watch

- The shared schema lives under `src/schemas/` and is consumed by both the
  host CLI and the API/worker. Some older CLI help/documentation still refers
  to the former `schema/` directory.
- API result/session/ownership metadata expires; there is no durable job
  registry, automatic object cleanup, provider-token auto-refresh, or
  coordinated multi-worker watershed cache. Configure OAuth and S3 credentials
  before using job routes; jobs from before this integration are not migrated.
- The API/worker now has focused automated tests, but there is no configured
  linter/formatter or full scientific-computation integration test suite.
- Most of `fimserve`'s original functionality (streamflow retrieval, plotting,
  evaluation, ML enhancement) is disabled in the patched `__init__.py`; only
  download + core HAND-FIM compute are active.

## Agent workflow docs

- `docs/agents/` holds the issue-tracker (Jira `CAM`, Research Project `CAM-1034`), triage-label, and domain-doc config read by the engineering skills.
- `.github/pull_request_template.md` is the PR template (Jira link, summary, testing, checklist).
