"""Export für das Labor im Dashboard: ``out/sandbox.tif`` und ``out/sandbox.json``.

Das Labor (Route ``/labor`` im Winddashboard) rechnet die Abschichtung in
einem kleinen Arbeitsgebiet im Browser neu. Dafür braucht es nicht die fertigen
Abstandszonen, sondern die ungepufferten Quellen (die der Nutzer editiert) und
die festen Ausschlüsse, je Kriterium einzeln abschaltbar. Beides steht im
Haupt-TIF schon als eigene Bänder; diese Datei packt sie nur als Bits um, damit
der Browser für ein Fenster vier statt 25 Bänder per HTTP-Range holt.

Abgeleitet ausschließlich aus ``out/abschichtung.tif`` (+ Manifest) und der
Bundeslandmaske aus ``derived/prep/admin/bundesland_masken.parquet`` (dieselbe
Rasterung wie ``pipeline.validate._build_bundesland_code_raster``).

Bänder (alle uint16, 25 m, EPSG:31287, Gitter des Haupt-TIF, gekachelt 512):

1. ``quellen``  Bit je editierbarer Quellfamilie (siehe ``QUELLEN``)
2. ``fest``     Bit je festem Ausschluss/Info-Kriterium (siehe ``FEST``)
3. ``land``     Bundesland-Code 1-9 (Reihenfolge der Maskendatei), 0 = außerhalb
4. ``referenz`` Ergebnisbänder des Produzenten für den Paritätstest im Browser
5. ``hoehe_klasse25`` Höhenklasse floor(dgm / 25 m), 0 = keine Daten

Die Windleistungsdichte (150 m) steht wegen der Dateigröße in einer eigenen
Datei ``out/sandbox_pd.tif`` (ein Band ``pd150_w`` = round(pd) in W/m², uint16,
0 = keine Daten, gleiches Gitter).

Band 5 kommt aus demselben DGM wie beim Produzenten, damit das Labor die
Höhenschwelle in 25-m-Schritten verschieben kann. Die Hangneigung liegt je
100-m-Block in ``out/sandbox_wind.tif`` (Band 4, ``pipeline/export/sandbox_wind.py``).

Die genaue Belegung steht zusätzlich in ``out/sandbox.json`` (Vertrag, den das
Dashboard liest). Die lizenzierte Standortdatei der Bestandsanlagen (Band 33)
geht bewusst nicht ein.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import rasterio
import rasterio.shutil
from rasterio.features import rasterize
from rasterio.windows import Window

from pipeline import contract, runtime
from pipeline.kern import abschichtung_common as common

SCHEMA = "1.0.0"

# (bit, schlüssel, bandname im Haupt-TIF, abstand in m, beschriftung)
QUELLEN: list[tuple[int, str, str, float | None, str]] = [
    (0, "siedlung", "official_settlement_source", None, "Siedlung (Wohnbauland)"),
    (1, "hig", "haeuser_im_gruenen_source", 750.0, "Häuser im Grünen"),
    (2, "nichtwohn", "nonresidential_hulls_source", 25.0, "Nicht-Wohn-Hüllen"),
    (3, "seilbahn_geb", "cableway_buildings_source", 50.0, "Seilbahn-Gebäude"),
    (4, "gebaeude", "general_buildings_source", 25.0, "Sonstige Gebäude"),
]

# (bit, schlüssel, bandname, gruppe, beschriftung, zählt als Ausschluss)
FEST: list[tuple[int, str, str, str, str, bool]] = [
    (0, "hig_noe", "haeuser_im_gruenen_noe_pdf", "Mensch", "Häuser im Grünen NÖ (SekROP-Zonen)", True),
    (1, "autobahn", "road_motorway_trunk", "Mensch", "Autobahnen, Schnellstraßen", True),
    (2, "landesstrasse", "road_federal_state", "Mensch", "Bundes- und Landesstraßen", True),
    (3, "bahn", "rail_main", "Mensch", "Bahnstrecken", True),
    (4, "seilbahn", "cableway_people_150m", "Mensch", "Personenseilbahnen", True),
    (5, "militaer", "military_restricted_area", "Mensch", "Militär", True),
    (6, "flughafen", "airport_area_major", "Mensch", "Flughafenareale", True),
    (7, "anflug", "airport_runway_corridor_5km", "Mensch", "An- und Abflugkorridore", True),
    (8, "freileitung", "power_lines_110kv_plus", "Mensch", "Freileitungen ≥ 110 kV", True),
    (9, "natur", "nature_protection_areas", "Natur", "Amtliche Schutzgebiete", True),
    (10, "hang", "geography_slope_too_steep", "Geografie", "Hangneigung > 15°", True),
    (11, "hoehe", "geography_elevation_too_high", "Geografie", "Seehöhe > 2.500 m", True),
    (12, "wind", "geography_wind_too_low", "Geografie", "Zu wenig Wind", True),
    (13, "wasser", "geography_water_bodies", "Geografie", "Gewässer", True),
    (14, "zonen", "official_wind_zoning", "Info", "Amtliche Windkraftzonen", False),
]

# (bit, schlüssel, bandname)
REFERENZ: list[tuple[int, str, str]] = [
    (0, "rest_roh", "available_after_all_exclusions_raw"),
    (1, "siedlung_zone", "settlement_buffer"),
    (2, "hig_zone", "haeuser_im_gruenen"),
    (3, "nichtwohn_zone", "nonresidential_hulls_buffer"),
    (4, "seilbahn_geb_zone", "cableway_buildings_buffer"),
    (5, "gebaeude_zone", "general_buildings_buffer"),
    (6, "alle_ausschluesse", "all_exclusions"),
    (7, "rest_10ha", "available_cleaned_min_10ha"),
]

STRIPE = 1024
HOEHE_KLASSE_M = 25.0
PD_SKALA = 1.0
BAENDER = ["quellen", "fest", "land", "referenz", "hoehe_klasse25"]


def hoehe_klasse(dem: np.ndarray) -> np.ndarray:
    """floor(dgm / 25 m) als uint16; 0 ohne DGM (NaN oder 0 wie beim Produzenten)."""
    fin = np.isfinite(dem) & (dem != 0.0)
    return np.where(fin, np.floor(np.where(fin, dem, 0.0) / HOEHE_KLASSE_M), 0).astype(np.uint16)


def pd_w(pd: np.ndarray) -> np.ndarray:
    """Leistungsdichte 150 m als round(pd) in W/m², uint16 (≤ 65535); 0 = keine Daten."""
    fin = np.isfinite(pd)
    return np.where(fin, np.clip(np.rint(np.where(fin, pd, 0.0) / PD_SKALA), 0, 65535), 0).astype(np.uint16)


def write_pd(pd150: np.ndarray, profile: dict, out: Path) -> None:
    """``sandbox_pd.tif``: ein Band ``pd150_w`` auf dem 25-m-Gitter, COG."""
    prof = dict(profile, count=1)
    tmp = out.with_suffix(".tmp.tif")
    with rasterio.open(tmp, "w", **prof) as dst:
        for row in range(0, pd150.shape[0], STRIPE):
            h = min(STRIPE, pd150.shape[0] - row)
            dst.write(pd_w(pd150[row : row + h]), 1, window=Window(0, row, pd150.shape[1], h))
        dst.set_band_description(1, "pd150_w")
    rasterio.shutil.copy(tmp, out, driver="COG", compress="DEFLATE", predictor="2",
                         blocksize=512, overviews="NONE", bigtiff="IF_SAFER")
    tmp.unlink()


def _band_index(manifest: dict) -> dict[str, int]:
    return {b["name"]: int(b["index"]) for b in manifest["bands"]}


def _sha256_prefix(path: Path, n: int = 12) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()[:n]


def bundesland_raster(shape, transform) -> tuple[np.ndarray, dict[int, str]]:
    gdf = runtime.read_vector(contract.PREP_FILES["admin"]["bundesland_masken"])
    codes = {i + 1: name for i, name in enumerate(gdf["BL"].tolist())}
    arr = rasterize(
        ((geom, code) for code, geom in zip(codes.keys(), gdf.geometry, strict=True)),
        out_shape=shape,
        transform=transform,
        fill=0,
        dtype="uint8",
        all_touched=False,
    )
    return arr, codes


def pack(src, idx: dict[str, int], spec, window: Window) -> np.ndarray:
    out = np.zeros((int(window.height), int(window.width)), dtype=np.uint16)
    for entry in spec:
        bit, name = entry[0], entry[2]
        band = src.read(idx[name], window=window)
        out |= (band.astype(bool).astype(np.uint16) << bit)
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tif", type=Path, default=contract.OUT / "abschichtung.tif")
    ap.add_argument("--out", type=Path, default=contract.OUT / "sandbox.tif")
    args = ap.parse_args(argv)

    manifest_path = args.tif.with_suffix(".bands.json")
    manifest = json.loads(manifest_path.read_text())
    idx = _band_index(manifest)
    params = manifest["parameters"]

    with rasterio.open(args.tif) as src:
        shape, transform, crs = src.shape, src.transform, src.crs
        land, codes = bundesland_raster(shape, transform)
        grid = {"shape": shape, "transform": transform, "crs": crs, "bounds": src.bounds}
        dem = common.read_prep_raster(contract.PREP_FILES["gelaende"]["dgm"], grid)
        pd150 = common.read_prep_raster(contract.PREP_FILES["gelaende"]["wind_pd_150"], grid)
        profile = {
            "driver": "GTiff",
            "dtype": "uint16",
            "count": len(BAENDER),
            "width": shape[1],
            "height": shape[0],
            "crs": crs,
            "transform": transform,
            "tiled": True,
            "blockxsize": 512,
            "blockysize": 512,
            "compress": "deflate",
            "predictor": 2,
            "interleave": "band",
            "BIGTIFF": "IF_SAFER",
        }
        tmp = args.out.with_suffix(".tmp.tif")
        with rasterio.open(tmp, "w", **profile) as dst:
            for row in range(0, shape[0], STRIPE):
                h = min(STRIPE, shape[0] - row)
                win = Window(0, row, shape[1], h)
                dst.write(pack(src, idx, QUELLEN, win), 1, window=win)
                dst.write(pack(src, idx, FEST, win), 2, window=win)
                dst.write(land[row : row + h].astype(np.uint16), 3, window=win)
                dst.write(pack(src, idx, REFERENZ, win), 4, window=win)
                dst.write(hoehe_klasse(dem[row : row + h]), 5, window=win)
                print(f"  sandbox: Zeile {row + h}/{shape[0]}", flush=True)
            del dem
            for i, d in enumerate(BAENDER, start=1):
                dst.set_band_description(i, d)

    # Kopfdaten vorne (IFD am Dateianfang), damit der Browser mit wenigen
    # Range-Anfragen auskommt.
    rasterio.shutil.copy(tmp, args.out, driver="COG", compress="DEFLATE", predictor="2",
                         blocksize=512, overviews="NONE", bigtiff="IF_SAFER")
    tmp.unlink()
    write_pd(pd150, profile, args.out.with_name("sandbox_pd.tif"))
    del pd150

    settlement = json.loads(params["SETTLEMENT_BUFFER_BY_BL"])
    meta = {
        "schema": SCHEMA,
        "quelle_tif": args.tif.name,
        "quelle_sha256": _sha256_prefix(args.tif),
        "band_schema": params.get("BAND_SCHEMA"),
        "crs": "EPSG:31287",
        "pixel_m": float(transform.a),
        "width": shape[1],
        "height": shape[0],
        "origin": [float(transform.c), float(transform.f)],
        "baender": BAENDER,
        "quellen": [
            {"bit": b, "key": k, "band": n, "abstand_m": a, "label": l} for b, k, n, a, l in QUELLEN
        ],
        "fest": [
            {"bit": b, "key": k, "band": n, "gruppe": g, "label": l, "ausschluss": x}
            for b, k, n, g, l, x in FEST
        ],
        "referenz": [{"bit": b, "key": k, "band": n} for b, k, n in REFERENZ],
        "laender": {str(c): n for c, n in codes.items()},
        "siedlung_abstand_je_land": settlement,
        "siedlung_abstand_grenze_m": 1000.0,
        "abstand_regel": "Zelle in Zone, wenn (dx² + dy²) ≤ (abstand / pixel)² in Zellen, "
        "wie pipeline.kern.distance_engine.circular_kernel",
        "hoehe_max_m": float(params["ELEVATION_MAX_M"]),
        "hang_max_grad": float(params["SLOPE_MAX_DEG"]),
        "hoehe_klasse_m": HOEHE_KLASSE_M,
        "wind_min_w_m2": float(params["PD_MIN_AT_150M_W_M2"]),
        "pd_datei": "sandbox_pd.tif",
        "pd_skala": PD_SKALA,
        "wind_regel": "sandbox_pd.tif Band 1 pd150_w = round(pd) in W/m²; ausgeschlossen, wenn pd fehlt (0) "
        "oder pd < min",
        "gelaende_regel": "Höhe: Band 5 = floor(dgm/25), ausgeschlossen wenn klasse ≥ T/25 (also dgm ≥ T; "
        "Produzent: dgm > T, bei T = Vorgabe daher fest-Bit 11 verwenden); 0 = keine Daten. "
        "Hang: sandbox_wind.tif Band 4 hang_pct (Prozent je 100-m-Block), ausgeschlossen wenn "
        "hang_pct > tan(grad)·100",
        "min_flaeche_ha": float(params.get("MIN_FRAGMENT_AREA_HA", 10)),
    }
    args.out.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print(f"geschrieben: {args.out} und {args.out.with_suffix('.json')}")
    write_osm_turbines(args.out.with_name("sandbox_wka_osm.json"))


def write_osm_turbines(path: Path) -> None:
    """Bestandsanlagen aus OpenStreetMap als Punkte (EPSG:31287) für das Labor.

    Quelle ist die OSM-Prep-Stufe (``windpower``: generator:source=wind oder
    man_made=wind_turbine), NICHT das lizenzierte Standortverzeichnis. Das
    Labor lädt die Datei lokal, statt die Overpass-API abzufragen (langsam,
    Anfragelimit). Flächen/Linien gehen mit ihrem Schwerpunkt ein.
    """
    gdf = runtime.read_vector(contract.PREP_FILES["osm"]["windpower"])
    pts = gdf.geometry.centroid
    coords = sorted({(round(p.x, 1), round(p.y, 1)) for p in pts if not p.is_empty})
    path.write_text(json.dumps({
        "quelle": "OpenStreetMap (ODbL), Prep-Stufe windpower",
        "crs": "EPSG:31287",
        "punkte": coords,
    }))
    print(f"geschrieben: {path} ({len(coords)} Anlagen)")


if __name__ == "__main__":
    main()
