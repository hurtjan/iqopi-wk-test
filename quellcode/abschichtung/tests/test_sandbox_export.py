"""Labor-Exporte (pipeline/export/flaechenlabor.py, sandbox*.py, windrosen.py, tools/sandbox_paritaet.py).

Die GRIB-Tests laufen immer (synthetische Nachricht im Speicher). Alle übrigen
prüfen fertige Produkte unter ``out/`` und überspringen sich einzeln, wenn das
jeweilige Produkt fehlt (``make export-sandbox`` / ``make export-sandbox-wind``
noch nicht gelaufen) - gleiche Konvention wie ``tests/test_export_wka_bestand.py``.
"""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline import contract  # noqa: E402
from pipeline.export import flaechenlabor, sandbox, windrosen  # noqa: E402

MANIFEST = contract.OUT / "abschichtung.bands.json"
HAUPT_TIF = contract.OUT / "abschichtung.tif"
SANDBOX_TIF = contract.OUT / "sandbox.tif"
SANDBOX_JSON = contract.OUT / "sandbox.json"
WIND_TIF = contract.OUT / "sandbox_wind.tif"
WINDROSEN = contract.OUT / "windrosen.json"
PD_TIF = contract.OUT / "sandbox_pd.tif"
WIND_JSON = contract.OUT / "sandbox_wind.json"
FL_TIF = contract.OUT / "flaechenlabor.tif"
FL_JSON = contract.OUT / "flaechenlabor.json"
FL_GEL = contract.OUT / "flaechenlabor_gelaende.tif"


def _braucht(*pfade: Path):
    fehlt = [str(p) for p in pfade if not p.exists()]
    return pytest.mark.skipif(bool(fehlt), reason=f"fehlt: {', '.join(fehlt)} - Export noch nicht gelaufen")


# --- 1. Bitbelegung -----------------------------------------------------------

SPECS = {"quellen": sandbox.QUELLEN, "fest": sandbox.FEST, "referenz": sandbox.REFERENZ}


@pytest.mark.parametrize("name", list(SPECS))
def test_bits_eindeutig_und_in_uint16(name):
    bits = [e[0] for e in SPECS[name]]
    keys = [e[1] for e in SPECS[name]]
    assert len(set(bits)) == len(bits)
    assert len(set(keys)) == len(keys)
    assert all(0 <= b < 16 for b in bits)


@_braucht(MANIFEST)
def test_bandnamen_im_manifest():
    namen = {b["name"] for b in json.loads(MANIFEST.read_text())["bands"]}
    fehlend = [e[2] for spec in SPECS.values() for e in spec if e[2] not in namen]
    assert not fehlend, f"Bänder nicht im Manifest: {fehlend}"


@_braucht(SANDBOX_JSON)
def test_sandbox_json_passt_zu_konstanten():
    meta = json.loads(SANDBOX_JSON.read_text())
    assert meta["schema"] == sandbox.SCHEMA
    assert meta["baender"] == sandbox.BAENDER
    assert meta["hoehe_klasse_m"] == 25.0 and meta["pd_skala"] == 1.0
    assert meta["pd_datei"] == "sandbox_pd.tif"
    assert "hang_skala" not in meta
    assert meta["wind_min_w_m2"] == pytest.approx(159.497, abs=1e-3)
    assert meta["hoehe_max_m"] > 0 and 0 < meta["hang_max_grad"] < 90
    assert [(e["bit"], e["key"], e["band"], e["abstand_m"]) for e in meta["quellen"]] == [
        (b, k, n, a) for b, k, n, a, _ in sandbox.QUELLEN
    ]
    assert [(e["bit"], e["key"], e["band"], e["ausschluss"]) for e in meta["fest"]] == [
        (b, k, n, x) for b, k, n, _, _, x in sandbox.FEST
    ]
    assert [(e["bit"], e["key"], e["band"]) for e in meta["referenz"]] == [tuple(e) for e in sandbox.REFERENZ]
    # Haupt-TIF trägt 25.00000000000001 als Pixelgröße (Gleitkomma-Rest).
    assert meta["pixel_m"] == pytest.approx(25.0, abs=1e-9)
    assert set(meta["laender"].values()) == set(meta["siedlung_abstand_je_land"])


# --- 2. Parität ---------------------------------------------------------------


@_braucht(FL_TIF, FL_GEL, FL_JSON)
def test_paritaet_fenster_parndorf():
    import rasterio

    from tools import sandbox_paritaet

    meta = json.loads(FL_JSON.read_text())
    with rasterio.open(FL_TIF) as ds, rasterio.open(FL_GEL) as gel:
        res = sandbox_paritaet.vergleiche_fenster(ds, meta, 625000, 470000, kante_m=5000.0, zusatz=gel)
    assert res["rest_roh"][0] == 0, res
    assert res["siedlung_zone"][0] <= 20, res
    # Gelände aus Rohwerten: Abweichungen nur durch Rundung genau an der Schwelle.
    assert res["hang_fest"][0] <= 20, res
    assert res["hoehe_fest"][0] <= 20, res
    assert res["wind_fest"][0] <= 20, res


# --- 2a. Flächenlabor ----------------------------------------------------------


def test_flaechenlabor_skalierung():
    x = np.array([np.nan, 0.0, 1.0, 159.497, 162.5, 1e9], np.float32)
    assert flaechenlabor.skaliert(x, 5.0).tolist() == [0, 1, 1, 32, 32, 65535]
    ok = np.array([True, True, False, True, True, True])
    assert flaechenlabor.skaliert(x, 0.01, ok).tolist() == [0, 1, 0, 15950, 16250, 65535]


@_braucht(FL_JSON)
def test_flaechenlabor_json():
    meta = json.loads(FL_JSON.read_text())
    assert meta["baender"] == ["quellen", "fest", "land", "referenz", "hoehe_klasse25"]
    assert meta["zusatz"] == [{"datei": "flaechenlabor_gelaende.tif", "baender": ["hang", "pd"]}]
    assert meta["skalen"] == {"hoehe_klasse25": 25.0, "hang": 0.01, "pd": 5.0}
    assert meta["weitergabe"] == "nur Labor, nicht Zenodo"
    for key in ("quelle_sha256", "band_schema", "origin", "width", "height", "pixel_m", "laender",
                "siedlung_abstand_je_land", "siedlung_abstand_grenze_m", "hoehe_max_m", "hang_max_grad",
                "wind_min_w_m2", "quellen", "fest", "referenz"):
        assert key in meta, key
    assert [(e["bit"], e["key"]) for e in meta["fest"]] == [(b, k) for b, k, *_ in sandbox.FEST]


@_braucht(FL_TIF, FL_GEL, HAUPT_TIF)
@pytest.mark.parametrize("datei,namen", [("flaechenlabor.tif", flaechenlabor.BAENDER),
                                         ("flaechenlabor_gelaende.tif", flaechenlabor.ZUSATZ["baender"])])
def test_flaechenlabor_tif_aufbau(datei, namen):
    import rasterio

    from tools import flaechenlabor_lesekosten as lk

    pfad = contract.OUT / datei
    with rasterio.open(pfad) as f, rasterio.open(HAUPT_TIF) as h:
        assert f.count == len(namen) and set(f.dtypes) == {"uint16"}
        assert list(f.descriptions) == namen
        assert (f.width, f.height, f.transform) == (h.width, h.height, h.transform)
    k = lk.kopf(pfad)
    assert k["planar"] == 2 and (k["tw"], k["th"]) == (512, 512)
    assert k["kopf_ende"] <= k["erste_kachel"], "Kopfdaten nicht am Dateianfang"
    assert pfad.stat().st_size < 100e6


# --- 2b. Gelände: Blockhang = wiederholter 25-m-Hang ---------------------------


def test_slope_100_wiederholt_gleich_slope_percent():
    from pipeline.kern import abschichtung_common as common

    rng = np.random.default_rng(1)
    dem = rng.uniform(200, 2000, size=(43, 57)).astype(np.float32)  # nicht blockbündig
    s100 = common.slope_100_percent(dem, 25.0, 25.0)
    assert s100.shape == (11, 15)
    voll = common.slope_percent(dem, 25.0, 25.0)
    np.testing.assert_array_equal(np.repeat(np.repeat(s100, 4, 0), 4, 1)[:43, :57], voll)


def test_hoehe_klasse_und_pd():
    dem = np.array([np.nan, 0.0, 24.9, 25.0, 2499.99, 2500.0, 3797.0], np.float32)
    assert sandbox.hoehe_klasse(dem).tolist() == [0, 0, 0, 1, 99, 100, 151]
    pd = np.array([np.nan, 0.4, 159.49, 70000.0], np.float32)
    assert sandbox.pd_w(pd).tolist() == [0, 0, 159, 65535]


def test_wind_skalierung():
    from pipeline.export import sandbox_wind

    x = np.array([np.nan, 0.0, 0.004, 0.83, 7.456], np.float32)
    assert sandbox_wind.skaliere(x, 100).tolist() == [0, 1, 1, 83, 746]


@_braucht(PD_TIF, SANDBOX_TIF)
def test_sandbox_pd_gitter():
    import rasterio

    with rasterio.open(PD_TIF) as p, rasterio.open(SANDBOX_TIF) as s:
        assert p.count == 1 and p.dtypes[0] == "uint16" and p.descriptions[0] == "pd150_w"
        assert (p.width, p.height, p.transform) == (s.width, s.height, s.transform)
    assert PD_TIF.stat().st_size < 100e6


# --- 3. GRIB1-Leser -----------------------------------------------------------


def test_ibm_float():
    assert windrosen._ibm(bytes([0x41, 0x10, 0x00, 0x00])) == 1.0
    assert windrosen._ibm(bytes([0xC2, 0x76, 0xA0, 0x00])) == -118.625
    assert windrosen._ibm(bytes([0x00, 0x00, 0x00, 0x00])) == 0.0


def test_vorzeichen_betrag():
    assert windrosen._s16(b"\x00\x05") == 5
    assert windrosen._s16(b"\x80\x05") == -5
    assert windrosen._s24(b"\x00\xbb\x80") == 48000
    assert windrosen._s24(b"\x80\x03\xe8") == -1000
    assert windrosen._u24(b"\x01\x02\x03") == 0x010203


def _s24_bytes(v: int) -> bytes:
    return ((abs(v) | (0x800000 if v < 0 else 0))).to_bytes(3, "big")


def _grib1_nachricht(werte_roh: list[int], param: int = 246, level: int = 100) -> bytes:
    """Kleinste GRIB1-Nachricht: 2x2 lat/lon, einfache Packung, 8 bit,
    Referenzwert 1.0, binärer und dezimaler Skalenfaktor 0."""
    pds = bytearray(28)
    pds[0:3] = (28).to_bytes(3, "big")
    pds[3] = 3
    pds[7] = 0x80  # GDS vorhanden, keine Bitmap
    pds[8] = param
    pds[9] = 105
    pds[10:12] = level.to_bytes(2, "big")
    pds[12:16] = bytes([24, 7, 15, 12])  # Jahr im Jahrhundert, Monat, Tag, Stunde
    pds[24] = 21  # Jahrhundert
    pds[26:28] = b"\x00\x00"
    gds = bytearray(32)
    gds[0:3] = (32).to_bytes(3, "big")
    gds[5] = 0
    gds[6:8] = (2).to_bytes(2, "big")
    gds[8:10] = (2).to_bytes(2, "big")
    gds[10:13] = _s24_bytes(48000)
    gds[13:16] = _s24_bytes(-1000)
    gds[17:20] = _s24_bytes(47750)
    gds[20:23] = _s24_bytes(-750)
    gds[27] = 0
    daten = bytes(werte_roh)
    bds = bytearray(11) + daten
    if len(bds) % 2:
        bds += b"\x00"
    bds[0:3] = len(bds).to_bytes(3, "big")
    bds[3] = ((len(bds) - 11 - len(daten)) * 8) & 0x0F
    bds[4:6] = b"\x00\x00"
    bds[6:10] = bytes([0x41, 0x10, 0x00, 0x00])
    bds[10] = 8
    total = 8 + len(pds) + len(gds) + len(bds) + 4
    return b"GRIB" + total.to_bytes(3, "big") + b"\x01" + bytes(pds) + bytes(gds) + bytes(bds) + b"7777"


def test_read_grib1_synthetisch(tmp_path):
    p = tmp_path / "mini.grib"
    p.write_bytes(_grib1_nachricht([0, 1, 2, 3]) + _grib1_nachricht([10, 20, 30, 40], param=247))
    msgs = list(windrosen.read_grib1(p))
    assert len(msgs) == 2
    param, level, zeit, gitter, werte = msgs[0]
    assert (param, level) == (246, 100)
    assert zeit == (2024, 7, 15, 12)
    assert gitter == (2, 2, 48.0, -1.0, 47.75, -0.75, 0)
    np.testing.assert_allclose(werte, [[1, 2], [3, 4]])
    assert msgs[1][0] == 247
    np.testing.assert_allclose(msgs[1][4], [[11, 21], [31, 41]])


# --- 4. windrosen.json --------------------------------------------------------


@_braucht(WINDROSEN)
def test_windrosen_plausibel():
    meta = json.loads(WINDROSEN.read_text())
    assert meta["sektoren"] == 36
    assert len(meta["zellen"]) == meta["gitter"]["ni"] * meta["gitter"]["nj"]
    for z in meta["zellen"]:
        freq, ratio = np.array(z["freq"]), np.array(z["ratio"])
        assert len(freq) == len(ratio) == 36
        assert abs(freq.sum() - 1.0) <= 1e-3, (z["lat"], z["lon"])
        assert (ratio >= 0).all()
        assert abs((freq * ratio).sum() - 1.0) <= 0.05, (z["lat"], z["lon"])


# --- 5. sandbox_wind.tif ------------------------------------------------------


@_braucht(WIND_TIF, WIND_JSON, HAUPT_TIF, SANDBOX_TIF)
def test_sandbox_wind_plausibel():
    import rasterio

    with rasterio.open(WIND_TIF) as w, rasterio.open(HAUPT_TIF) as h, rasterio.open(SANDBOX_TIF) as s:
        assert w.crs.to_epsg() == 31287
        assert w.res == (100.0, 100.0)
        assert w.count == 4 and w.descriptions[3] == "hang_pct"
        assert (w.width, w.height) == (-(-h.width // 4), -(-h.height // 4))
        assert h.res == pytest.approx((25.0, 25.0), abs=1e-9)
        dx = (w.transform.c - h.transform.c) / 25.0
        dy = (w.transform.f - h.transform.f) / 25.0
        assert abs(dx - round(dx)) < 1e-6 and abs(dy - round(dy)) < 1e-6, (dx, dy)
        dx, dy = round(dx), round(dy)
        assert w.dtypes[0] == "uint16" and w.nodata == 0
        sk = json.loads(WIND_JSON.read_text())["skalen"]
        a = np.where(w.read(1) > 0, w.read(1) / sk["weibull_a"], np.nan)
        k = np.where(w.read(2) > 0, w.read(2) / sk["weibull_k"], np.nan)
        # Österreich-Maske: land-Band von sandbox.tif auf 100 m (Mitte jeder 4x4-Gruppe).
        land = s.read(3, out_shape=(s.height // 4, s.width // 4),
                      resampling=rasterio.enums.Resampling.nearest)
    oy, ox = int(-dy) // 4, int(dx) // 4
    ny, nx = min(land.shape[0], a.shape[0] - oy), min(land.shape[1], a.shape[1] - ox)
    innen = land[:ny, :nx] > 0
    a_at = a[oy:oy + ny, ox:ox + nx][innen]
    k_at = k[oy:oy + ny, ox:ox + nx][innen]
    a_at, k_at = a_at[np.isfinite(a_at)], k_at[np.isfinite(k_at)]
    assert a_at.size > 0.9 * innen.sum()
    assert 4.0 <= float(np.median(a_at)) <= 9.0
    # GWA-k liegt in inneralpinen Tälern teils unter 1 (1. Perzentil ~0.83),
    # daher nur Median im Bereich 1-3 und alle Werte positiv.
    assert 1.0 <= float(np.median(k_at)) <= 3.0
    assert float(k_at.min()) > 0.0 and float(k_at.max()) <= 4.0
