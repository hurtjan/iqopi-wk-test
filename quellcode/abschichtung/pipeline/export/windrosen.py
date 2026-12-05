"""Windrosen für das Labor: ``out/windrosen.json`` aus ERA5 (GRIB1).

Quelle: ``data/windkraft/era5_wind_2024_2025.grib`` (Kopie von
``windkraft_ö_karten/data/rea_windrichtungen.grib``; stündliche u/v-Komponenten,
2024-01-01 bis 2025-12-31, ECMWF-Parameter 246/247 = Wind in 100 m).

Je ERA5-Gitterzelle 36 Sektoren zu 10° (Sektor s deckt die Richtung
s·10° ± 5° ab, meteorologisch: Richtung, AUS der der Wind kommt):

* ``freq``  Anteil der Stunden aus diesem Sektor (Summe 1)
* ``ratio`` mittlere Geschwindigkeit im Sektor / mittlere Geschwindigkeit
  über alle Stunden

Das Dashboard verteilt damit den Ertrag aus dem Windatlas (Weibull A/k) auf
die Richtungen; der Gesamtwert bleibt der des Windatlas.

Kein eccodes nötig: GRIB1 mit einfacher Packung (Gitter lat/lon) wird hier
direkt gelesen. Andere Packungen brechen mit einer Fehlermeldung ab.
"""

from __future__ import annotations

import argparse
import json


from pathlib import Path

import numpy as np

from pipeline import contract

SEKTOREN = 36
PARAM_U, PARAM_V = 246, 247  # 100u, 100v (ECMWF Tabelle 128)


def _u24(b: bytes) -> int:
    return (b[0] << 16) | (b[1] << 8) | b[2]


def _s16(b: bytes) -> int:
    v = (b[0] << 8) | b[1]
    return -(v & 0x7FFF) if v & 0x8000 else v


def _s24(b: bytes) -> int:
    v = _u24(b)
    return -(v & 0x7FFFFF) if v & 0x800000 else v


def _ibm(b: bytes) -> float:
    s = -1.0 if b[0] & 0x80 else 1.0
    e = b[0] & 0x7F
    m = _u24(b[1:4])
    return s * m / float(1 << 24) * 16.0 ** (e - 64)


def read_grib1(path: Path):
    """Liefert je Nachricht (param, level, zeit, gitter, werte)."""
    data = path.read_bytes()
    pos = 0
    while True:
        pos = data.find(b"GRIB", pos)
        if pos < 0:
            return
        total = _u24(data[pos + 4 : pos + 7])
        if data[pos + 7] != 1:
            raise SystemExit(f"GRIB-Edition {data[pos + 7]} nicht unterstützt")
        p = pos + 8
        pds_len = _u24(data[p : p + 3])
        pds = data[p : p + pds_len]
        flag = pds[7]
        param = pds[8]
        level = (pds[10] << 8) | pds[11]
        century = pds[24]
        year = (century - 1) * 100 + pds[12]
        zeit = (year, pds[13], pds[14], pds[15])
        dscale = _s16(pds[26:28])
        p += pds_len
        if not flag & 0x80:
            raise SystemExit("GRIB ohne GDS nicht unterstützt")
        gds_len = _u24(data[p : p + 3])
        gds = data[p : p + gds_len]
        if gds[5] != 0:
            raise SystemExit(f"Gittertyp {gds[5]} nicht unterstützt")
        ni = (gds[6] << 8) | gds[7]
        nj = (gds[8] << 8) | gds[9]
        la1 = _s24(gds[10:13]) / 1000.0
        lo1 = _s24(gds[13:16]) / 1000.0
        la2 = _s24(gds[17:20]) / 1000.0
        lo2 = _s24(gds[20:23]) / 1000.0
        gitter = (ni, nj, la1, lo1, la2, lo2, gds[27])
        p += gds_len
        if flag & 0x40:
            raise SystemExit("GRIB mit Bitmap nicht unterstützt")
        bds_len = _u24(data[p : p + 3])
        bds = data[p : p + bds_len]
        if bds[3] & 0xF0:
            raise SystemExit("nur einfache Gitterpunkt-Packung unterstützt")
        unused = bds[3] & 0x0F
        e = _s16(bds[4:6])
        r = _ibm(bds[6:10])
        nbits = bds[10]
        n = ni * nj
        raw = np.frombuffer(bds[11:], dtype=np.uint8)
        if nbits == 0:
            werte = np.full(n, r, dtype=np.float64)
        else:
            bits = np.unpackbits(raw)[: n * nbits].reshape(n, nbits)
            weights = (1 << np.arange(nbits - 1, -1, -1)).astype(np.uint64)
            x = (bits.astype(np.uint64) * weights).sum(axis=1).astype(np.float64)
            werte = (r + x * 2.0**e) / 10.0**dscale
        yield param, level, zeit, gitter, werte.reshape(nj, ni)
        pos += total


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--grib", type=Path, default=contract.DATA / "windkraft" / "era5_wind_2024_2025.grib")
    ap.add_argument("--out", type=Path, default=contract.OUT / "windrosen.json")
    ap.add_argument("--info", action="store_true", help="nur Inhalt auflisten")
    args = ap.parse_args(argv)

    if args.info:
        seen: dict[tuple, int] = {}
        first = {}
        for param, level, zeit, gitter, _ in read_grib1(args.grib):
            key = (param, level, gitter)
            seen[key] = seen.get(key, 0) + 1
            first.setdefault(key, zeit)
        for k, v in seen.items():
            print(k, v, "ab", first[k])
        return

    pending: dict[tuple, np.ndarray] = {}
    gitter_ref = None
    counts = None
    speed_sum = None
    speed_total = None
    hours = 0
    for param, _level, zeit, gitter, werte in read_grib1(args.grib):
        if param not in (PARAM_U, PARAM_V):
            continue
        if gitter_ref is None:
            gitter_ref = gitter
            nj, ni = werte.shape
            counts = np.zeros((SEKTOREN, nj, ni))
            speed_sum = np.zeros((SEKTOREN, nj, ni))
            speed_total = np.zeros((nj, ni))
        elif gitter != gitter_ref:
            raise SystemExit("wechselndes Gitter")
        other = PARAM_V if param == PARAM_U else PARAM_U
        if (other, zeit) in pending:
            o = pending.pop((other, zeit))
            u, v = (werte, o) if param == PARAM_U else (o, werte)
            speed = np.hypot(u, v)
            # Richtung, aus der der Wind kommt: 0° = Nord, im Uhrzeigersinn
            richtung = (np.degrees(np.arctan2(-u, -v)) + 360.0) % 360.0
            sektor = np.floor((richtung + 5.0) / 10.0).astype(int) % SEKTOREN
            for s in range(SEKTOREN):
                m = sektor == s
                counts[s][m] += 1
                speed_sum[s][m] += speed[m]
            speed_total += speed
            hours += 1
        else:
            pending[(param, zeit)] = werte
    if gitter_ref is None:
        raise SystemExit("keine 100-m-Windkomponenten gefunden")
    ni, nj, la1, lo1, la2, lo2, scan = gitter_ref
    mean_all = speed_total / hours
    freq = counts / hours
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = np.where(counts > 0, speed_sum / np.maximum(counts, 1) / mean_all, 0.0)
    lats = np.linspace(la1, la2, nj)
    lons = np.linspace(lo1, lo2, ni)
    zellen = []
    for j in range(nj):
        for i in range(ni):
            zellen.append(
                {
                    "lat": round(float(lats[j]), 4),
                    "lon": round(float(lons[i]), 4),
                    "mittel_ms": round(float(mean_all[j, i]), 3),
                    "freq": [round(float(x), 5) for x in freq[:, j, i]],
                    "ratio": [round(float(x), 4) for x in ratio[:, j, i]],
                }
            )
    meta = {
        "schema": "1.0.0",
        "quelle": "ERA5 (Copernicus Climate Change Service), stündlich, Wind in 100 m",
        "datei": args.grib.name,
        "stunden": hours,
        "sektoren": SEKTOREN,
        "sektor_regel": "Sektor s = Richtung (aus der der Wind kommt) in [s*10-5, s*10+5) Grad",
        "gitter": {"ni": ni, "nj": nj, "lat1": la1, "lon1": lo1, "lat2": la2, "lon2": lo2},
        "zellen": zellen,
    }
    args.out.write_text(json.dumps(meta, ensure_ascii=False))
    print(f"geschrieben: {args.out} ({hours} Stunden, {ni}x{nj} Zellen)")


if __name__ == "__main__":
    main()
