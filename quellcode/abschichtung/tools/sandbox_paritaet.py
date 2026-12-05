"""Paritätsprüfung für das Flächenlabor: rechnet die Abschichtung in Fenstern aus
``out/flaechenlabor.tif`` so nach, wie es der Browser tut (exakte euklidische
Distanztransformation je Quellfamilie, Schwellwert, Verodern), und vergleicht
mit den Referenzbändern des Produzenten (Band ``referenz``) sowie
Höhe/Hang/Wind bei Vorgabeschwellen mit den festen Bits 10-12.

Aufruf:  python -m tools.sandbox_paritaet [--tif out/flaechenlabor.tif]

Gibt je Fenster und je Zone die Zahl abweichender Zellen aus.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window
from scipy import ndimage

from pipeline import contract

# Testfenster: Mittelpunkt (Ost, Nord) in EPSG:31287, Kantenlänge 20 km.
FENSTER = {
    "NÖ/Bgld Grenze (Parndorf)": (625000, 470000),
    "NÖ Weinviertel": (600000, 520000),
    "Stmk Süd": (560000, 330000),
    "OÖ Innviertel": (380000, 470000),
    "Ktn Saualpe": (500000, 330000),
    "NÖ/Stmk Wechsel": (585000, 400000),
}
KANTE_M = 20000.0
RAND_M = 1500.0


def zone(src: np.ndarray, abstand_m: float, pixel: float) -> tuple[np.ndarray, np.ndarray]:
    if not src.any():
        return np.zeros(src.shape, bool), np.full(src.shape, np.inf)
    d = ndimage.distance_transform_edt(~src)
    r = abstand_m / pixel
    return d * d <= r * r + 1e-9, d


def rechne(q, f, land, meta) -> dict[str, np.ndarray]:
    pixel = meta["pixel_m"]
    bits = {e["key"]: e for e in meta["quellen"]}
    out: dict[str, np.ndarray] = {}

    # Siedlung mit Grenzregel: je Herkunftsland ein Distanzfeld.
    sied = (q >> bits["siedlung"]["bit"]) & 1 == 1
    je_land = meta["siedlung_abstand_je_land"]
    grenze = meta["siedlung_abstand_grenze_m"]
    zs = np.zeros(q.shape, bool)
    for code, name in meta["laender"].items():
        c = int(code)
        s = sied & (land == c)
        if not s.any():
            continue
        _, d = zone(s, 1.0, pixel)
        eigen = je_land[name] / pixel
        fremd = min(je_land[name], grenze) / pixel
        r = np.where(land == c, eigen, fremd)
        zs |= d * d <= r * r + 1e-9
    s0 = sied & (land == 0)
    if s0.any():
        zs |= zone(s0, grenze, pixel)[0]
    out["siedlung_zone"] = zs

    for key, ref in [("hig", "hig_zone"), ("nichtwohn", "nichtwohn_zone"),
                     ("seilbahn_geb", "seilbahn_geb_zone"), ("gebaeude", "gebaeude_zone")]:
        e = bits[key]
        out[ref] = zone((q >> e["bit"]) & 1 == 1, e["abstand_m"], pixel)[0]
    fest_aus = 0
    for e in meta["fest"]:
        if e["ausschluss"]:
            fest_aus |= 1 << e["bit"]
    hig_noe = next(e["bit"] for e in meta["fest"] if e["key"] == "hig_noe")
    out["hig_zone"] = out["hig_zone"] | ((f >> hig_noe) & 1 == 1)
    alle = (out["siedlung_zone"] | out["hig_zone"] | out["nichtwohn_zone"] | out["seilbahn_geb_zone"]
            | out["gebaeude_zone"] | ((f & fest_aus) != 0))
    out["alle_ausschluesse"] = alle & (land > 0)
    out["rest_roh"] = ~alle & (land > 0)
    return out


def vergleiche_fenster(ds, meta: dict, x: float, y: float, kante_m: float = KANTE_M,
                       rand_m: float = RAND_M, zusatz=None) -> dict[str, tuple[int, int]]:
    """Rechnet ein quadratisches Fenster (Mittelpunkt x/y, EPSG:31287) aus
    ``flaechenlabor.tif`` nach und liefert je Zone (abweichende Zellen,
    Referenzzellen) im Inneren ohne Rand. Bänder nach Name aus ``meta["baender"]``,
    hang/pd aus der Zusatzdatei ``zusatz`` (offenes Dataset, ``meta["zusatz"]``)."""
    refbit = {e["key"]: e["bit"] for e in meta["referenz"]}
    band = {name: (ds, i) for i, name in enumerate(meta["baender"], start=1)}
    for z in meta.get("zusatz", []):
        band.update({name: (zusatz, i) for i, name in enumerate(z["baender"], start=1)})
    inv = ~ds.transform
    pixel = meta["pixel_m"]
    rand = int(rand_m / pixel)
    c0, r0 = inv * (x - kante_m / 2, y + kante_m / 2)
    n = int(kante_m / pixel)
    win = Window(int(c0) - rand, int(r0) - rand, n + 2 * rand, n + 2 * rand)

    def lies(name):
        quelle, i = band[name]
        return quelle.read(i, window=win, boundless=True, fill_value=0)

    q, f, land, ref = (lies(k) for k in ("quellen", "fest", "land", "referenz"))
    res = rechne(q, f, land, meta)
    inner = (slice(rand, rand + n), slice(rand, rand + n))
    ergebnis = {}
    for key, arr in res.items():
        r = (ref >> refbit[key]) & 1 == 1
        ergebnis[key] = (int((arr != r)[inner].sum()), int(r[inner].sum()))
    # Gelände/Wind aus Rohwerten gegen die festen Bits (Vorgabeschwellen).
    festbit = {e["key"]: e["bit"] for e in meta["fest"]}
    masken = gelaende_masken(lies("hoehe_klasse25"), lies("pd"), lies("hang"), meta)
    for key, arr in masken.items():
        r = (f >> festbit[key]) & 1 == 1
        ergebnis[f"{key}_fest"] = (int((arr != r)[inner].sum()), int(r[inner].sum()))
    return ergebnis


def gelaende_masken(hoehe_klasse, pd, hang, meta: dict, hoehe_max_m: float | None = None,
                    hang_max_grad: float | None = None, wind_min: float | None = None) -> dict[str, np.ndarray]:
    """Höhe, Hang und Wind aus den gespeicherten Bändern, wie im Browser
    (Wert = gespeichert × skalen[band], 0 = keine Daten).

    Höhe in 25-m-Klassen: ausgeschlossen ab klasse ≥ T/25 (dgm ≥ T); der
    Produzent schließt dgm > T aus - Abweichung nur bei dgm genau T. Wind in
    5-W/m²-Schritten: Abweichung nur nahe der Schwelle."""
    sk = meta["skalen"]
    hmax = meta["hoehe_max_m"] if hoehe_max_m is None else hoehe_max_m
    grad = meta["hang_max_grad"] if hang_max_grad is None else hang_max_grad
    wmin = meta["wind_min_w_m2"] if wind_min is None else wind_min
    return {
        "hoehe": (hoehe_klasse > 0) & (hoehe_klasse * sk["hoehe_klasse25"] >= hmax),
        # Ohne DGM ist hang = 0: kein Hangausschluss, wie beim Produzenten (isfinite(dem)).
        "hang": (hang > 0) & (hang * sk["hang"] > np.tan(np.radians(grad)) * 100.0),
        "wind": (pd == 0) | (pd * sk["pd"] < wmin),
    }


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tif", type=Path, default=contract.OUT / "flaechenlabor.tif")
    args = ap.parse_args(argv)
    meta = json.loads(args.tif.with_suffix(".json").read_text())
    summe: dict[str, list[int]] = {}
    zusatz_pfad = args.tif.with_name(meta["zusatz"][0]["datei"])
    with rasterio.open(args.tif) as ds, rasterio.open(zusatz_pfad) as zusatz:
        for name, (x, y) in FENSTER.items():
            res = vergleiche_fenster(ds, meta, x, y, zusatz=zusatz)
            for key, (d, t) in res.items():
                summe.setdefault(key, [0, 0])
                summe[key][0] += d
                summe[key][1] += t
            zeilen = [f"{key}={d}/{t}" for key, (d, t) in res.items()]
            print(f"{name:28s} " + "  ".join(zeilen), flush=True)
    print(f"{'Summe':28s} " + "  ".join(f"{k}={d}/{t}" for k, (d, t) in summe.items()))


if __name__ == "__main__":
    main()
