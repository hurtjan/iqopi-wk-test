"""Windraster für Stufe 2 des Labors: ``out/sandbox_wind.tif``.

Vier Bänder (uint16, skaliert, 0 = keine Daten; EPSG:31287, 100 m, Gitter bündig mit dem 25-m-Gitter
des Haupt-TIF: jede 100-m-Zelle deckt genau 4 × 4 Zellen):

1. ``weibull_a``  Weibull-Skalenparameter A in 150 m Höhe (m/s)
2. ``weibull_k``  Weibull-Formparameter k in 150 m Höhe
3. ``hoehe``      Geländehöhe (m ü. A.), Mittel der 25-m-Zellen
4. ``hang_pct``   Hangneigung in Prozent je 100-m-Block, genau ``slope_100_pct``
   des Produzenten (``abschichtung_common.slope_100_percent`` auf dem prep-DGM,
   NaN durch den Median gefüllt; Blöcke ab Gitterursprung, unten/rechts
   aufgefüllt - dieselben Zellen wie dieses Raster)

Quellen: Global Wind Atlas 3 (DTU/World Bank, „combined Weibull" A und k in
150 m, ~250 m in WGS84), Kopie aus dem Altrepo unter
``data/windkraft/globalwindatlas/``; Geländehöhe aus ``data/gelaende/DGM_R25.tif``.
Umprojiziert bilinear (A, k) bzw. gemittelt (Höhe).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import rasterio
import rasterio.shutil
from rasterio.enums import Resampling
from rasterio.transform import Affine
from rasterio.warp import reproject

from pipeline import contract
from pipeline.kern import abschichtung_common as common

ZELLE_M = 100.0
# Skalierung je Band: gespeichert = round(wert · skala), uint16.
SKALEN = {"weibull_a": 100, "weibull_k": 1000, "hoehe": 10, "hang_pct": 100}


def skaliere(arr: np.ndarray, skala: float) -> np.ndarray:
    """round(arr · skala) als uint16, 1..65535 für gültige Werte, 0 für NaN."""
    fin = np.isfinite(arr)
    v = np.clip(np.rint(np.where(fin, arr, 0.0) * skala), 1, 65535)
    return np.where(fin, v, 0).astype(np.uint16)


def hang_100(transform: Affine, shape: tuple[int, int], block: int) -> np.ndarray:
    """Hang je 100-m-Zelle wie in ``build_geography_masks`` (vor dem Wiederholen)."""
    grid = common.load_grid()
    t = grid["transform"]
    if (t.c, t.f) != (transform.c, transform.f) or abs(t.a * block - transform.a) > 1e-6:
        raise SystemExit("prep-DGM und Windraster haben nicht denselben Ursprung")
    dem = common.read_prep_raster(contract.PREP_FILES["gelaende"]["dgm"], grid)
    dem[dem == 0.0] = np.nan
    hang = common.slope_100_percent(common.fill_dem(dem), abs(t.a), abs(t.e), block)
    if hang.shape != shape:
        raise SystemExit(f"Hangraster {hang.shape} passt nicht zu {shape}")
    return hang.astype(np.float32)


def main(argv: list[str] | None = None) -> None:
    gwa = contract.DATA / "windkraft" / "globalwindatlas"
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--a", type=Path, default=gwa / "AUT_combined-Weibull-A_150m.tif")
    ap.add_argument("--k", type=Path, default=gwa / "AUT_combined-Weibull-k_150m.tif")
    ap.add_argument("--dgm", type=Path, default=contract.DATA / "gelaende" / "DGM_R25.tif")
    ap.add_argument("--out", type=Path, default=contract.OUT / "sandbox_wind.tif")
    args = ap.parse_args(argv)

    with rasterio.open(args.dgm) as dgm:
        f = int(round(ZELLE_M / dgm.res[0]))
        width = int(np.ceil(dgm.width / f))
        height = int(np.ceil(dgm.height / f))
        t = dgm.transform
        transform = Affine(ZELLE_M, 0, t.c, 0, -ZELLE_M, t.f)
        crs = dgm.crs
        hoehe = np.zeros((height, width), np.float32)
        reproject(
            source=rasterio.band(dgm, 1),
            destination=hoehe,
            src_transform=dgm.transform,
            src_crs=crs,
            dst_transform=transform,
            dst_crs=crs,
            resampling=Resampling.average,
            src_nodata=dgm.nodata,
            dst_nodata=np.nan,
        )

    def warp(path: Path) -> np.ndarray:
        with rasterio.open(path) as src:
            out = np.full((height, width), np.nan, np.float32)
            reproject(
                # GWA-Dateien tragen kein CRS; Gitter ist WGS84 (Lon/Lat).
                source=src.read(1),
                destination=out,
                src_transform=src.transform,
                src_crs="EPSG:4326",
                dst_transform=transform,
                dst_crs=crs,
                resampling=Resampling.bilinear,
                src_nodata=np.nan,
                dst_nodata=np.nan,
            )
            return out

    hang = hang_100(transform, (height, width), f)
    a = warp(args.a)
    k = warp(args.k)
    profile = {
        "driver": "GTiff",
        "dtype": "uint16",
        "count": 4,
        "width": width,
        "height": height,
        "crs": crs,
        "transform": transform,
        "nodata": 0,
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
        "compress": "deflate",
        "predictor": 2,
    }
    tmp = args.out.with_suffix(".tmp.tif")
    with rasterio.open(tmp, "w", **profile) as dst:
        for i, (name, arr) in enumerate(zip(SKALEN, (a, k, hoehe, hang)), start=1):
            dst.write(skaliere(arr, SKALEN[name]), i)
            dst.set_band_description(i, name)
            dst.update_tags(i, skala=str(SKALEN[name]), wert="gespeichert / skala")
    rasterio.shutil.copy(tmp, args.out, driver="COG", compress="DEFLATE", predictor="2",
                         blocksize=256, overviews="NONE")
    tmp.unlink()
    meta = {
        "schema": "1.0.0",
        "crs": "EPSG:31287",
        "pixel_m": ZELLE_M,
        "width": width,
        "height": height,
        "origin": [float(transform.c), float(transform.f)],
        "baender": list(SKALEN),
        "skalen": SKALEN,
        "nodata": 0,
        "regel": "Wert = gespeichert / skala; 0 = keine Daten (echte Werte werden auf mindestens 1 gesetzt). "
        "Weibull k kann unter 1 liegen (inneralpine Täler).",
    }
    args.out.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print(f"geschrieben: {args.out} ({width}x{height}, {ZELLE_M:g} m)")


if __name__ == "__main__":
    main()
