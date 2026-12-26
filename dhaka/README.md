# Dhaka in 3D

A realistic aerial model of Dhaka built from open data and rendered through `blender-cli`.

```bash
cd dhaka
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python fetch.py                # about 2.5 minutes, 450 MB; later runs download nothing
.venv/bin/python build_city.py model     # heights and building types, about 1 minute
.venv/bin/python build_city.py east      # meshes for one area in config.json
./draw.sh motijheel '{"view":"motijheel"}' 32
```

Views are listed in `config.json`: `rampura`, `malibagh`, `khilgaon`, `mugda`, `motijheel` and the overview `east`.
Tests: `.venv/bin/python -m pytest tests`

## What is real and what is filled in

| From data | Estimated or invented |
|---|---|
| Building outlines, roads, flyovers, railways, metro, water, parks | Most building heights: only 3.4% are tagged, the rest come from a corrected satellite estimate (mean error 4.4 m on unseen blocks) |
| Ground colour, and roof colour on very large roofs (Sentinel-2, 10 m) | Wall colours, windows, balconies, other roofs, tanks, roof gardens |
| Where vegetation grows (Sentinel-2) | Individual trees, vehicles, trains |

Roads and railways marked as under construction are left out, including this part of the Dhaka Elevated Expressway.

## Sources

`sources.lock.json` lists every file with its address, licence and checksum: Overture Maps Foundation (including OpenStreetMap contributors, Google and Microsoft buildings), Google Open Buildings 2.5D Temporal, and Copernicus Sentinel-2.
