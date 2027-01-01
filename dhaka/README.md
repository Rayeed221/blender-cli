# Dhaka in 3D

A realistic aerial model of Dhaka built from open data and rendered through `blender-cli`.

```bash
cd dhaka
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python fetch.py                # about 2.5 minutes, 450 MB; later runs download nothing
.venv/bin/python build_city.py model     # heights and building types, about 1 minute
.venv/bin/python build_city.py east      # meshes for eastern Dhaka, about 1.5 minutes
./draw.sh scene                          # out/dhaka.blend, one file with every view
./draw.sh motijheel 3840x2400 24         # out/motijheel.png
```

The views are in `config.json`: `rampura`, `malibagh`, `khilgaon`, `mugda`, `motijheel`, `bracu`, `kamalapur` and the overview `east`.
In Blender 5.2, open `dhaka.blend` and step through frames 1 to 8 to switch between them.

4K pictures of the refined version (see below): [Rampura](images/rampura.jpg), [Malibagh](images/malibagh.jpg), [Khilgaon](images/khilgaon.jpg), [Mugda](images/mugda.jpg), [Motijheel](images/motijheel.jpg), [BRAC University](images/bracu.jpg), [Kamalapur](images/kamalapur.jpg), [overview](images/east.jpg).
Show the credit line from [ATTRIBUTION.md](ATTRIBUTION.md) wherever you use them.

Tests: `.venv/bin/python -m pytest tests`

## What is real and what is filled in

| From data | Estimated or invented |
|---|---|
| Building outlines, roads, flyovers, railways, metro, water, parks | Most building heights: only 3.4% are tagged, the rest come from a corrected satellite estimate (mean error 4.4 m on unseen blocks) |
| Ground colour, and roof colour on very large roofs (Sentinel-2, 10 m) | Wall colours, windows, balconies, other roofs, tanks, roof gardens |
| Where vegetation grows (Sentinel-2) | Individual trees, vehicles, trains |

Roads and railways marked as under construction are left out, including this part of the Dhaka Elevated Expressway.

A refined version corrects the roads, buildings, trees and poles of all of eastern Dhaka, and lines up one square kilometre of Rampura with an open drone photo:

```bash
.venv/bin/python refine.py photo                          # drone photo, seconds
.venv/bin/python refine.py google                         # reads through a 3.6 GB file, keeps this city only
MAPILLARY_TOKEN=... .venv/bin/python refine_city.py poles # about 3 minutes, needs your own free Mapillary token
.venv/bin/python refine.py buildings                      # the photographed square, about 1 minute
.venv/bin/python refine_city.py buildings                 # everything around it, about 1.5 minutes
.venv/bin/python build_city.py east refined               # about 5 minutes
./draw.sh refined                                         # out/dhaka_refined.blend
BLEND=out/dhaka_refined.blend ./draw.sh rampura 3840x2400 24
```

[REFINEMENT_PLAN.md](REFINEMENT_PLAN.md) shows the result and lists what is still inaccurate, with measurements, and how to fix it.

## Fly a drone through it

`simulator.py` turns one square kilometre of the refined city into a solid world for Gazebo Harmonic, with an ArduPilot drone and a ROS 2 bridge:

```bash
.venv/bin/python simulator.py motijheel    # out/gazebo/dhaka_motijheel, under a minute
```

[gazebo/README.md](gazebo/README.md) has the steps to install and fly, and to make labelled LiDAR scans and point clouds for training (`gazebo/pointcloud.py`).

## Film of a drone flight

`film.py` renders a drone flying down the avenue to Shapla Chattar. Each frame is its own picture, so a stopped render goes on where it was:

```bash
blender -b out/dhaka_refined.blend -P film.py -- crop     # seconds
blender -b out/film/city.blend -P film.py -- render       # out/film/frames, about 24 s a frame on 4 cores
blender -b out/film/city.blend -P film.py -- again        # some frames a second time, to compare
.venv/bin/python film.py check                            # same angle, no displacement, no jumps?
.venv/bin/python film.py video                            # out/film/drone.mp4
```

Route, speed, length and quality are under `film` in `config.json`.

## Landmarks

| Landmark | Known | Estimated or invented |
|---|---|---|
| Kamalapur station | 36 shells on 49 columns, 17.98 m high; position, hall size and platform roofs from the map | Exact shell curve, height where the shells spring, building under the canopy |
| BRAC University, Merul Badda | Site from the map; L-shaped roof, sports field and height of about 54 m to the main roof from the satellite image and its shadow; nine academic storeys raised over a park and pond, five blocks with breezeways, louvres with climbing plants, solar roof with track and pool | Block widths, louvre pattern, colours, park layout, pool position |
| Shapla Chattar | Position and size of the round pool | Size and petals of the flower, about 9 m high |
| Kamalapur container depot | Boundary, tracks, roads and buildings | Every container |

## Sources

See [ATTRIBUTION.md](ATTRIBUTION.md) for credits and licences, and `sources.lock.json` for addresses and checksums.
