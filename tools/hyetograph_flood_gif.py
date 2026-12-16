"""Animated hyetograph + flooded area, same timesteps as ky_100k_tributaries_2022storm.gif."""
import json, re
from pathlib import Path
import numpy as np, pandas as pd, rasterio, xarray as xr
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
import imageio.v2 as imageio

ROOT = Path(__file__).resolve().parent.parent
OUTPUTS = ROOT / 'HAND_FIM_Flood_GIF/e6f9c14e-bfe3-4442-834d-f05eb925ca32/outputs'
NC = ROOT / 'precip_ky_2022/precip_output/precip_huc05100201_hourly_mm.nc'
HUC_GEOJSON = ROOT / 'precip_ky_2022/precip_output/huc05100201.geojson'
OUT_GIF = ROOT / 'precip_ky_2022/precip_output/hyetograph_flood_2022storm.gif'
OUT_PNG = ROOT / 'precip_ky_2022/precip_output/hyetograph_flood_2022storm.png'
FPS = 6

# Flooded area per timestep (same scenarios/order as the tributary GIF)
scen = sorted(p for p in OUTPUTS.iterdir() if p.is_dir() and (p / 'manifest.json').exists())
times, area = [], []
for d in scen:
    m = re.search(r'(\d{4}-\d{2}-\d{2})_T(\d{2})(\d{2})Z', d.name)
    times.append(pd.Timestamp(f'{m[1]} {m[2]}:{m[3]}'))
    a = 0.0
    for t in json.loads((d / 'manifest.json').read_text())['tiles']:
        p = d / t['huc'] / f"{t['row']}_{t['col']}.cog"
        if p.exists():
            with rasterio.open(p) as src:
                a += (src.read(1) == 1).sum() * abs(src.res[0] * src.res[1])
    area.append(a / 1e6)
times, area = pd.DatetimeIndex(times), np.array(area)

# Basin-mean hourly precip (mm/h) over the HUC8; each value is the hour ending at its timestamp
import shapely
from shapely.geometry import shape
ds = xr.open_dataset(NC)
gj = json.loads(HUC_GEOJSON.read_text())
geom = shape(gj['features'][0]['geometry'] if 'features' in gj else gj)
inside = shapely.contains_xy(geom, ds.lon.values, ds.lat.values)
pt = pd.DatetimeIndex(ds.time.values)
pm = pd.Series(np.nanmean(ds.precip_mm.values[:, inside], axis=1), index=pt)
pm = pm[(pm.index >= times[0] - pd.Timedelta('1h')) & (pm.index <= times[-1])]
cum = pm.cumsum()

xl = (times[0] - pd.Timedelta('2h'), times[-1] + pd.Timedelta('2h'))
HOUR = pd.Timedelta('1h')

def draw(i=None):
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(10, 5.6), dpi=100, sharex=True,
                                 gridspec_kw=dict(height_ratios=[1, 1], hspace=0.08))
    a1.bar(pm.index - HOUR, pm.values, width=1/24, align='edge', color='tab:blue')
    a1.set_ylabel('Basin-mean precip (mm/h)'); a1.invert_yaxis() if False else None
    a1b = a1.twinx(); a1b.plot(cum.index, cum.values, 'k', lw=1.2); a1b.set_ylabel('Cumulative (mm)')
    a2.fill_between(times, area, color='tab:red', alpha=0.35); a2.plot(times, area, color='tab:red', lw=1.5)
    a2.set_ylabel('Flooded area (km²)')
    a1.set_title('North Fork Kentucky (HUC8 05100201): precipitation and resulting HAND-FIM flooding')
    for ax in (a1, a2):
        ax.set_xlim(xl); ax.grid(alpha=0.3)
    if i is not None:
        for ax in (a1, a2):
            ax.axvline(times[i], color='k', lw=2, zorder=10)
        a2.plot(times[i], area[i], 'ko', ms=7, zorder=11)
        a1.text(0.01, 0.93, f'{times[i]:%Y-%m-%d %H:%M} UTC', transform=a1.transAxes, va='top', fontweight='bold',
                bbox=dict(fc='white', ec='0.6'))
    a2.set_xlabel('UTC'); fig.autofmt_xdate()
    fig.subplots_adjust(left=0.08, right=0.92, top=0.93, bottom=0.14)
    return fig

draw().savefig(OUT_PNG); plt.close('all')
frames = []
for i in range(len(times)):
    fig = draw(i); fig.canvas.draw()
    frames.append(np.asarray(fig.canvas.buffer_rgba())[..., :3].copy()); plt.close(fig)
imageio.mimsave(OUT_GIF, frames, duration=1000 / FPS, loop=0)
print(len(frames), 'frames ->', OUT_GIF, '| peak flooded', area.max().round(1), 'km² at', times[area.argmax()])
print('precip data ends', pm.index[-1], '| scenario span', times[0], times[-1])
