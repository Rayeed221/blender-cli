# Colorful 3D map of Dhaka: revised plan

Status: approved 2026-12-26, central Dhaka first. Steps 1 and 2 are built; step 3's realistic look was approved the same day.
Replaces the 10-milestone plan. Numbers marked "measured" come from throwaway tests on 2026-12-26 in the cloud session (4 CPU cores, 15 GB RAM, no GPU, Blender 5.2.0 LTS, blender-cli 0.8.2).

## Change of direction, 2026-12-26

You asked for two changes after seeing the first tests. They override anything below that disagrees.

- **Everything is rendered for a real-life view.** Natural materials, daylight, haze, true building heights (no exaggeration) and a drone-style camera replace the colour palettes and map look.
- **Rampura, Malibagh, Khilgaon, Mugda and Motijheel must be rendered.** Each gets its own view, plus one overview of all five.
- **Landmarks and delivery.** Shapla Chattar, Kamalapur station and the new BRAC University campus are modelled by hand. Each view is rendered at 3840 x 2400, and the 3D scene is delivered as one `.blend` file.

The data has no photos of walls, so layouts are real while facades are believable stand-ins.

The next round, accurate positions and street details, is proposed in [dhaka/REFINEMENT_PLAN.md](../../../dhaka/REFINEMENT_PLAN.md).

## Goal

A vivid 3D map of Dhaka that is recognisable at a glance and built only from open data. It can be rebuilt by running a few scripts, and blender-cli drives every Blender step.

**Deliverables, in order**

1. **Central Dhaka poster**, 8K, angled view, from Old Dhaka and the Buriganga up to Gulshan-Banani (about 10 x 14 km).
2. **Whole-city view**, 8K, same style.
3. **Four 4K close-ups**: Hatirjheel, Old Dhaka riverfront, Parliament, Motijheel.
4. Attribution file and rebuild instructions.

**Not included:** animation, web/GLB tiles, a straight-down map, Savar and other outer areas. Each can be added later from the same city data.

**What would make this a failure:** a brown or grey blur, buildings too small to see, or any data we cannot legally credit and publish.

## What testing changed

| Old plan | Measured or found | New plan |
|---|---|---|
| Split the city into 2 km tiles, with queues, LODs, linked files and seam audits | All 870,950 core-Dhaka footprints fit in **one mesh**: 4 s to build, 42 s to render at 1080p/32 samples, 4.7 GB RAM | No tiles. One mesh per layer |
| Merge OSM, Overture and Google footprints ourselves | Overture already merges them: 698,551 OSM + 133,745 Google + 38,664 Microsoft. Every shape is valid | Use Overture alone. No merging or repair stage |
| DuckDB, Geofabrik, STAC services | Their hosts are blocked here. The same data is in public buckets that work: all seven Dhaka layers downloaded in 45 s | Read the buckets directly with `pyarrow` and `rasterio` |
| Four height tiers led by tags | Only **3.4%** of buildings have a height or floor count | Google's height raster is the main source, corrected against tags |
| Copernicus terrain, FABDEM | Copernicus GLO-30 includes building tops, and Dhaka's 4-14 m relief is invisible at this scale. FABDEM's non-commercial licence breaks the open-data rule | Flat ground, recessed water |
| Sentinel-2 cloud-free mosaic | Host blocked. Single scenes from 18 Dec 2025 have 0% cloud on all four tiles covering Dhaka | Use those scenes to find vegetation |
| Random colour per building | Lovely close up, but averages to **brown** at city scale | Colour by district and height, with a small per-building shift |
| blender-cli image comparison (RMSE/MAE) and JSONL journal | Neither exists in 0.8.2 | A short NumPy image check. No journal needed without tiles |
| Pinned dataset release | Overture's bucket currently lists only its two latest releases, so a pinned link will expire | Keep our own copy of the Dhaka extract |

## Approaches considered

- **A. One city mesh, rendered here on CPU (chosen).** Simplest, and already shown to work. Cost: final 8K renders are slow, though they run unattended.
- **B. The original tiled pipeline.** Needed only for much more detail or area than a machine can hold. We are at about a third of RAM, so it adds the most work for no visible gain.
- **C. Same as A, but final renders on a GPU machine.** Faster finals with the same scripts. A fallback if 8K proves too slow or too large for memory.

## Where it lives

Everything goes in one `dhaka/` folder, so the npm package and its tests are untouched (`package.json` publishes only listed files).

```
dhaka/
  config.json      bounds, origin, dataset versions, crops
  fetch.py         download + checksums
  build_city.py    heights, classes, meshes -> .npz
  geometry.py      mesh helpers
  scene.py         bpy: load meshes, materials, light, cameras
  landmarks.py     bpy: hand-modelled landmarks
  finish.py        title, legend, scale, credits, image checks
  ATTRIBUTION.md   README.md
  data/ out/       not committed
```

Coordinates use EPSG:32646 in metres, minus one fixed origin near Farmgate. 1 Blender unit = 1 m.

## Steps

### 1. Data
Fetch Overture release `2026-12-16.0` (buildings, roads and rail, water, land use, land cover, infrastructure), the 2023 Google Open Buildings 2.5D height raster at 2 m, and the 18 Dec 2025 Sentinel-2 scenes. Record source, version, licence and SHA-256 for each.

**Done when** every layer covers the full area and a second run downloads nothing.

### 2. City model
- **Heights:** use a tagged height, then tagged floors x 3.2 m, then the raster, then the median of nearby buildings. Record which source each building used.
- **Correct the raster.** In a 25 km2 central test window, 87% of buildings had a usable value. Towers look right (16+ floors: median 56 m), but 6-9 floor blocks read about 11 m where 20-28 m is expected. Correlation with tagged floors was only 0.54. Fit a correction on part of the tagged buildings and test it on the rest.
- **Classes:** residential low/mid/tower, commercial, civic, education, religious, industrial. 96% of buildings have no use tag, so most get their class from height, footprint size and surrounding land use.
- **Meshes:** buildings with flat shading (the test looked like rounded pebbles without it), roads by rank, raised flyovers and the MRT-6 viaduct, recessed water, parks, tree points.

**Done when** no building lacks a height, the held-out height error is reported and beats the raw raster, and building counts match the source minus logged removals.

### 3. Look test on Hatirjheel -> **your approval**
A 3 x 3 km area with final materials, light, trees and water, in two or three palette options. Starting direction: cream, coral, terracotta and teal buildings, emerald parks, turquoise lakes, deep green rivers, dark slate roads, low golden sun. AgX colour, fixed exposure.

This also settles height exaggeration. Median raster height in the test window was 7 m, so 1.0x will look flat from far away; compare 1.0x, 1.5x and 2.0x. Any exaggeration is stated on the poster.

**Done when** you pick a look.

### 4. Landmarks and full composition -> **your approval**
Model Parliament, Ahsan Manzil, Shaheed Minar, Baitul Mukarram and Curzon Hall in code, replacing the plain blocks. All five are in the Overture data by name. Then 1080p drafts of all six views. Run one 8K test for time and memory here, before the finals depend on it.

**Done when** each landmark is recognisable in its close-up and you approve the framing.

### 5. Final renders and delivery
Render with `blender-cli render --detach`, add title, legend, north arrow, scale and credits, and check size, blank areas and clipped highlights. The angled view is orthographic, so the scale bar is labelled for the direction it measures.

**Done when** all six images pass the checks and the credits match the data log.

## Licences

| Data | Licence |
|---|---|
| Overture buildings, roads, water, land use (contains OSM) | ODbL |
| Google Open Buildings 2.5D | CC BY 4.0 or ODbL |
| Overture land cover (ESA WorldCover) | CC BY 4.0 |
| Sentinel-2 | Copernicus terms, credit required |

Published images need credits. If we also publish the processed building data, that data must stay under ODbL. Confirm exact wording at each source while writing `ATTRIBUTION.md`.

## Risks

- **Wrong mid-rise heights.** Correction in step 2; the credits will say heights are estimates.
- **8K time and memory are not measured.** 8K has 16 times the pixels of the 1080p test. Fallbacks: render in strips, reduce samples, or approach C.
- **Session storage is temporary.** Scripts and small results are committed. Data can be refetched in minutes. Finals are sent to you as they finish.
- **Overture releases expire.** At delivery, archive the Dhaka extract as a GitHub release, with your permission.

## Time

Roughly 2-4 hours of session time, mostly final renders running unattended, plus your two reviews. The 8K test in step 4 will replace this estimate with a real one.
