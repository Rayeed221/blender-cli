"""Download the open data for the Dhaka map into data/ and lock it by checksum.

Files that already match sources.lock.json are kept, so a second run downloads nothing.
"""
import hashlib, json, os, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

for _ca in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):  # let GDAL reuse the caller's CA bundle
    if os.environ.get(_ca):
        os.environ.setdefault("CURL_CA_BUNDLE", os.environ[_ca])
os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")

import numpy as np
import pyarrow.compute as pc, pyarrow.dataset as ds, pyarrow.fs as pafs, pyarrow.parquet as pq
import rasterio
from rasterio.transform import from_origin
from rasterio.windows import from_bounds

HERE = Path(__file__).parent
CFG = json.loads((HERE / "config.json").read_text())
DATA, LOCK = HERE / "data", HERE / "sources.lock.json"
LAYERS = {"building": "buildings", "segment": "transportation", "water": "base", "land_use": "base",
          "land_cover": "base", "infrastructure": "base"}
HEIGHTS = "https://storage.googleapis.com/open-buildings-temporal-data/v1/geotiffs/"
SENTINEL = "https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/"


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def is_current(path, entry):
    return bool(entry) and path.exists() and sha256(path) == entry["sha256"]


def overture(layer, path):
    w, s, e, n = CFG["lonlat_bounds"]
    box = lambda k: pc.field("bbox", k)
    root = f"overturemaps-us-west-2/release/{CFG['overture_release']}/theme={LAYERS[layer]}/type={layer}/"
    table = ds.dataset(root, filesystem=pafs.S3FileSystem(anonymous=True, region="us-west-2"), format="parquet").to_table(
        filter=(box("xmin") < e) & (box("xmax") > w) & (box("ymin") < n) & (box("ymax") > s))
    if not table.num_rows:
        raise RuntimeError(f"{layer}: no features returned")
    pq.write_table(table.sort_by("id"), path)
    return "s3://" + root


def write_tif(path, bands, res, names):
    l, _, _, t = CFG["utm_bounds"]
    with rasterio.open(path, "w", driver="GTiff", width=bands.shape[2], height=bands.shape[1], count=len(bands),
                       dtype="float32", crs=CFG["crs"], transform=from_origin(l, t, res, res), compress="deflate",
                       predictor=3, tiled=True) as d:
        d.write(bands)
        d.descriptions = names


def heights(path, res=2):
    """Building height and presence at 2 m, mosaicked from the 0.5 m source files."""
    folder = CFG["height_folder"]
    api = ("https://storage.googleapis.com/storage/v1/b/open-buildings-temporal-data/o?maxResults=1000"
           f"&fields=items(name)&prefix=v1/geotiffs/{folder}/")
    files = [i["name"].split("/")[-1] for i in json.load(urllib.request.urlopen(api, timeout=60))["items"]
             if i["name"].endswith(".tif")]
    l, b, r, t = CFG["utm_bounds"]
    out = np.full((2, (t - b) // res, (r - l) // res), np.nan, "f4")

    def part(name):
        with rasterio.open(HEIGHTS + folder + "/" + name) as s:
            q = s.bounds
            x0, x1, y0, y1 = max(l, q.left), min(r, q.right), max(b, q.bottom), min(t, q.top)
            if str(s.crs) != CFG["crs"] or x0 >= x1 or y0 >= y1:
                return
            shape = (2, round((y1 - y0) / res), round((x1 - x0) / res))
            a = s.read([2, 3], window=from_bounds(x0, y0, x1, y1, s.transform), out_shape=shape).astype("f4")
        a[a < 0] = np.nan  # nodata is -99
        i, j = round((t - y1) / res), round((x0 - l) / res)
        out[:, i:i + shape[1], j:j + shape[2]] = a

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(part, files))
    covered = np.isfinite(out[0]).mean()
    print(f"  height raster covers {covered:.1%}")
    if covered < 0.98:
        raise RuntimeError("height raster leaves gaps in the study area")
    write_tif(path, out, res, ("height_m", "presence"))
    return HEIGHTS + folder + "/"


def vegetation(path):
    """NDVI at 10 m from one cloud-free Sentinel-2 scene."""
    def band(b):
        with rasterio.open(f"{SENTINEL}{CFG['sentinel_scene']}/{b}.tif") as s:
            if str(s.crs) != CFG["crs"]:
                raise RuntimeError(f"unexpected CRS {s.crs}")
            return s.read(1, window=from_bounds(*CFG["utm_bounds"], s.transform)).astype("f4")
    with ThreadPoolExecutor(2) as pool:
        red, nir = pool.map(band, ("B04", "B08"))
    if (red == 0).mean() > 0.01:
        raise RuntimeError("Sentinel-2 scene does not cover the study area")
    write_tif(path, ((nir - red) / np.maximum(nir + red, 1))[None], 10, ("ndvi",))
    return SENTINEL + CFG["sentinel_scene"] + "/"


def true_colour(path):
    """Natural colour at 10 m from the same Sentinel-2 scene, for the ground."""
    with rasterio.open(f"{SENTINEL}{CFG['sentinel_scene']}/TCI.tif") as s:
        rgb = s.read(window=from_bounds(*CFG["utm_bounds"], s.transform)).astype("f4") / 255
    write_tif(path, rgb, 10, ("red", "green", "blue"))
    return SENTINEL + CFG["sentinel_scene"] + "/TCI.tif"


SOURCES = {f"{l}.parquet": (lambda p, l=l: overture(l, p), "Overture Maps " + CFG["overture_release"],
                            "ODbL-1.0" if l != "land_cover" else "CC-BY-4.0") for l in LAYERS}
SOURCES["heights.tif"] = (heights, "Google Open Buildings 2.5D Temporal 2023", "CC-BY-4.0")
SOURCES["truecolour.tif"] = (true_colour, "Copernicus Sentinel-2 L2A 2025-12-18", "Copernicus Sentinel data terms")
SOURCES["ndvi.tif"] = (vegetation, "Copernicus Sentinel-2 L2A 2025-12-18", "Copernicus Sentinel data terms")


def main():
    DATA.mkdir(exist_ok=True)
    lock = json.loads(LOCK.read_text()) if LOCK.exists() else {}
    fetched = 0
    for name, (get, title, licence) in SOURCES.items():
        path = DATA / name
        if is_current(path, lock.get(name)):
            print("current ", name)
            continue
        print("fetching", name, flush=True)
        tmp = path.with_name("part-" + name)
        url = get(tmp)
        tmp.replace(path)
        digest = sha256(path)
        if lock.get(name) and lock[name]["sha256"] != digest:
            print(f"  note: {name} differs from the locked copy; the lock file was updated")
        lock[name] = {"title": title, "url": url, "licence": licence, "sha256": digest, "bytes": path.stat().st_size}
        LOCK.write_text(json.dumps(lock, indent=2) + "\n")
        fetched += 1
    print(f"done: {fetched} fetched, {len(SOURCES) - fetched} already current")


if __name__ == "__main__":
    sys.exit(main())
