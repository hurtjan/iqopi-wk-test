"""Export für das Flächenlabor im Dashboard: ``out/flaechenlabor.tif`` + ``.json``.

Ein Produkt mit allem, was das Flächenlabor (Route ``/labor``) im Browser
braucht. NICHT Teil des Zenodo-Pakets: es enthält DGM-Höhen, Hangneigung und
Windleistungsdichte (Global Wind Atlas) als umgepackte Rohwerte (siehe
``docs/betrieb/weitergabe.md``). ``out/abschichtung.tif`` bleibt unverändert.

Zwei Dateien (Grenze 100 MB je Datei bei manchen Hostern): ``flaechenlabor.tif``
mit Bändern 1-5, ``flaechenlabor_gelaende.tif`` mit 6-7 (in der JSON unter
``zusatz``). Bänder (alle uint16, 25 m, EPSG:31287, Gitter des Haupt-TIF, 512er-Kacheln,
Band-Interleave, Kopfdaten am Dateianfang):

1. ``quellen``        Bit je editierbarer Quellfamilie (``sandbox.QUELLEN``)
2. ``fest``           Bit je festem Kriterium (``sandbox.FEST``)
3. ``land``           Bundesland-Code 1-9, 0 = außerhalb
4. ``referenz``       Ergebnisbits des Produzenten (``sandbox.REFERENZ``)
5. ``hoehe_klasse25`` floor(dgm / 25 m), 0 = keine Daten
6. ``hang``           Hangneigung in Prozent × 100 je 100-m-Block
                      (``slope_100_percent`` des Produzenten, auf 4 × 4 Zellen
                      wiederholt), 0 = kein DGM, gültige Werte ≥ 1
7. ``pd``             Windleistungsdichte 150 m, round(pd / 5) (5-W/m²-Schritte),
                      0 = keine Daten, gültige Werte ≥ 1

Wert = gespeichert × ``skalen[band]`` (Skalen in der JSON).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import rasterio
import rasterio.shutil
from rasterio.windows import Window

from pipeline import contract
from pipeline.export import sandbox
from pipeline.kern import abschichtung_common as common

SCHEMA = "1.0.0"
BAENDER = ["quellen", "fest", "land", "referenz", "hoehe_klasse25"]
# Wegen der Grenze von 100 MB je Datei in einer zweiten Datei desselben Produkts.
ZUSATZ = {"datei": "flaechenlabor_gelaende.tif", "baender": ["hang", "pd"]}
SKALEN = {"hoehe_klasse25": 25.0, "hang": 0.01, "pd": 5.0}
STRIPE = 1024
BLOCK = 4  # 100 m = 4 × 25 m


def skaliert(arr: np.ndarray, skala: float, gueltig: np.ndarray | None = None) -> np.ndarray:
    """round(arr / skala) als uint16; gültige Werte 1..65535, sonst 0."""
    fin = np.isfinite(arr) if gueltig is None else (gueltig & np.isfinite(arr))
    v = np.clip(np.rint(np.where(fin, arr, 0.0) / skala), 1, 65535)
    return np.where(fin, v, 0).astype(np.uint16)


def hang_block(dem: np.ndarray, transform) -> np.ndarray:
    """Hang in Prozent je 100-m-Block wie ``build_geography_masks`` (Form ceil(h/4) × ceil(w/4))."""
    d = np.where(dem == 0.0, np.nan, dem).astype(np.float32)
    return common.slope_100_percent(common.fill_dem(d), abs(transform.a), abs(transform.e), BLOCK)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tif", type=Path, default=contract.OUT / "abschichtung.tif")
    ap.add_argument("--out", type=Path, default=contract.OUT / "flaechenlabor.tif")
    args = ap.parse_args(argv)

    manifest = json.loads(args.tif.with_suffix(".bands.json").read_text())
    idx = sandbox._band_index(manifest)
    params = manifest["parameters"]

    with rasterio.open(args.tif) as src:
        shape, transform, crs = src.shape, src.transform, src.crs
        land, codes = sandbox.bundesland_raster(shape, transform)
        grid = {"shape": shape, "transform": transform, "crs": crs, "bounds": src.bounds}
        dem = common.read_prep_raster(contract.PREP_FILES["gelaende"]["dgm"], grid)
        hang100 = hang_block(dem, transform)
        pd150 = common.read_prep_raster(contract.PREP_FILES["gelaende"]["wind_pd_150"], grid)
        profile = {
            "driver": "GTiff", "dtype": "uint16", "count": len(BAENDER),
            "width": shape[1], "height": shape[0], "crs": crs, "transform": transform,
            "tiled": True, "blockxsize": 512, "blockysize": 512,
            "compress": "deflate", "predictor": 2, "interleave": "band", "BIGTIFF": "NO",
        }
        zusatz_pfad = args.out.with_name(ZUSATZ["datei"])
        tmp = args.out.with_suffix(".tmp.tif")
        tmp2 = zusatz_pfad.with_suffix(".tmp.tif")
        with rasterio.open(tmp, "w", **profile) as dst, \
                rasterio.open(tmp2, "w", **dict(profile, count=len(ZUSATZ["baender"]))) as dst2:
            for row in range(0, shape[0], STRIPE):
                h = min(STRIPE, shape[0] - row)
                win = Window(0, row, shape[1], h)
                d = dem[row : row + h]
                dem_ok = np.isfinite(d) & (d != 0.0)
                b0 = row // BLOCK  # STRIPE ist Vielfaches von 4
                hb = hang100[b0 : b0 + -(-h // BLOCK)]
                hang = np.repeat(np.repeat(hb, BLOCK, 0), BLOCK, 1)[:h, : shape[1]]
                dst.write(sandbox.pack(src, idx, sandbox.QUELLEN, win), 1, window=win)
                dst.write(sandbox.pack(src, idx, sandbox.FEST, win), 2, window=win)
                dst.write(land[row : row + h].astype(np.uint16), 3, window=win)
                dst.write(sandbox.pack(src, idx, sandbox.REFERENZ, win), 4, window=win)
                dst.write(sandbox.hoehe_klasse(d), 5, window=win)
                dst2.write(skaliert(hang, SKALEN["hang"], dem_ok), 1, window=win)
                dst2.write(skaliert(pd150[row : row + h], SKALEN["pd"]), 2, window=win)
                print(f"  flaechenlabor: Zeile {row + h}/{shape[0]}", flush=True)
            for ds_, namen in ((dst, BAENDER), (dst2, ZUSATZ["baender"])):
                for i, name in enumerate(namen, start=1):
                    ds_.set_band_description(i, name)
                    if name in SKALEN:
                        ds_.update_tags(i, skala=str(SKALEN[name]), wert="gespeichert * skala")
        del dem, pd150

    # Band-Interleave bleibt erhalten; COPY_SRC_OVERVIEWS legt die IFDs an den
    # Dateianfang, damit der Browser mit wenigen Range-Anfragen auskommt.
    for t, ziel in ((tmp, args.out), (tmp2, zusatz_pfad)):
        rasterio.shutil.copy(t, ziel, driver="GTiff", tiled=True, blockxsize=512, blockysize=512,
                             compress="DEFLATE", predictor=2, interleave="BAND",
                             copy_src_overviews=True, bigtiff="NO")
        t.unlink()

    meta = {
        "schema": SCHEMA,
        "produkt": "flaechenlabor",
        "weitergabe": "nur Labor, nicht Zenodo",
        "quelle_tif": args.tif.name,
        "quelle_sha256": sandbox._sha256_prefix(args.tif),
        "band_schema": params.get("BAND_SCHEMA"),
        "crs": "EPSG:31287",
        "pixel_m": float(transform.a),
        "width": shape[1],
        "height": shape[0],
        "origin": [float(transform.c), float(transform.f)],
        "dtype": "uint16",
        "nodata": 0,
        "baender": BAENDER,
        "zusatz": [ZUSATZ],
        "skalen": SKALEN,
        "quellen": [
            {"bit": b, "key": k, "band": n, "abstand_m": a, "label": l} for b, k, n, a, l in sandbox.QUELLEN
        ],
        "fest": [
            {"bit": b, "key": k, "band": n, "gruppe": g, "label": l, "ausschluss": x}
            for b, k, n, g, l, x in sandbox.FEST
        ],
        "referenz": [{"bit": b, "key": k, "band": n} for b, k, n in sandbox.REFERENZ],
        "laender": {str(c): n for c, n in codes.items()},
        "siedlung_abstand_je_land": json.loads(params["SETTLEMENT_BUFFER_BY_BL"]),
        "siedlung_abstand_grenze_m": 1000.0,
        "abstand_regel": "Zelle in Zone, wenn (dx² + dy²) ≤ (abstand / pixel)² in Zellen, "
        "wie pipeline.kern.distance_engine.circular_kernel",
        "hoehe_max_m": float(params["ELEVATION_MAX_M"]),
        "hang_max_grad": float(params["SLOPE_MAX_DEG"]),
        "wind_min_w_m2": float(params["PD_MIN_AT_150M_W_M2"]),
        "skalen_regel": "Wert = gespeichert × skalen[band] für hoehe_klasse25, hang, pd; 0 = keine Daten "
        "(gültige Werte sind mindestens 1)",
        "gelaende_regel": "Höhe: ausgeschlossen, wenn hoehe_klasse25 > 0 und hoehe_klasse25 ≥ T/25 (dgm ≥ T; "
        "Produzent: dgm > T, bei T = Vorgabe daher fest-Bit 11 verwenden). "
        "Hang: ausgeschlossen, wenn hang > 0 und hang × 0.01 > tan(grad) · 100 (Prozent je 100-m-Block); "
        "bei Vorgabe fest-Bit 10 verwenden",
        "wind_regel": "ausgeschlossen, wenn pd = 0 (keine Daten) oder pd × 5 < min (W/m²); "
        "bei Vorgabe fest-Bit 12 verwenden (5-W/m²-Rundung weicht nahe der Schwelle ab)",
        "min_flaeche_ha": float(params.get("MIN_FRAGMENT_AREA_HA", 10)),
    }
    args.out.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    for ziel in (args.out, zusatz_pfad):
        print(f"geschrieben: {ziel} ({ziel.stat().st_size / 1e6:.1f} MB)")
    print(f"geschrieben: {args.out.with_suffix('.json')}")


if __name__ == "__main__":
    main()
