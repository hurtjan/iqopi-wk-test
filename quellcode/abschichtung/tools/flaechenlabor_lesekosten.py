"""Lesekosten des Flächenlabor-TIF wie im Browser (geotiff.js über HTTP-Range).

Liest die TIFF-Kopfdaten selbst (klassisches TIFF, Little Endian), gibt die
Größe je Band und für ein Fenster die zu holenden Kacheln und Bytes aus.

Aufruf:  python -m tools.flaechenlabor_lesekosten [--tif out/flaechenlabor.tif] [--x 600000 --y 520000 --kante 20000]
"""

from __future__ import annotations

import argparse
import struct
from pathlib import Path

from pipeline import contract

TYPGROESSE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 11: 4, 12: 8, 16: 8}


def lies_ifd(f, off: int) -> tuple[dict[int, list], int, int]:
    """Tags des IFD bei ``off``; zusätzlich das höchste Byte der Kopfdaten und der nächste IFD."""
    f.seek(off)
    (n,) = struct.unpack("<H", f.read(2))
    tags, ende = {}, off + 2 + 12 * n + 4
    eintraege = [struct.unpack("<HHII", f.read(12)) for _ in range(n)]
    (naechster,) = struct.unpack("<I", f.read(4))
    for tag, typ, cnt, val in eintraege:
        groesse = TYPGROESSE.get(typ, 1) * cnt
        fmt = {3: "H", 4: "I", 16: "Q"}.get(typ)
        if groesse <= 4:
            roh = struct.pack("<I", val)[:groesse]
        else:
            f.seek(val)
            roh = f.read(groesse)
            ende = max(ende, val + groesse)
        tags[tag] = list(struct.unpack(f"<{cnt}{fmt}", roh)) if fmt else roh
    return tags, ende, naechster


def kopf(path: Path) -> dict:
    with path.open("rb") as f:
        assert f.read(4) == b"II*\x00", "nur klassisches Little-Endian-TIFF"
        (off,) = struct.unpack("<I", f.read(4))
        tags, ende, naechster = lies_ifd(f, off)
        while naechster:  # Übersichten/Masken (hier keine erwartet)
            _, e, naechster = lies_ifd(f, naechster)
            ende = max(ende, e)
    w, h = tags[256][0], tags[257][0]
    tw, th = tags[322][0], tags[323][0]
    nb = tags[277][0]
    return {
        "w": w, "h": h, "tw": tw, "th": th, "baender": nb,
        "planar": tags.get(284, [1])[0],
        "offsets": tags[324], "counts": tags[325],
        "kopf_ende": ende, "erste_kachel": min(o for o, c in zip(tags[324], tags[325]) if c),
        "groesse": path.stat().st_size,
    }


def fenster_kosten(k: dict, c0: int, r0: int, n: int) -> dict:
    """Kacheln und Bytes je Band für ein n × n-Fenster ab Spalte c0 / Zeile r0."""
    tx, ty = -(-k["w"] // k["tw"]), -(-k["h"] // k["th"])
    cols = range(c0 // k["tw"], (c0 + n - 1) // k["tw"] + 1)
    rows = range(r0 // k["th"], (r0 + n - 1) // k["th"] + 1)
    je_band = []
    for b in range(k["baender"]):
        ids = [b * tx * ty + r * tx + c for r in rows for c in cols]
        je_band.append((len(ids), sum(k["counts"][i] for i in ids)))
    return {"kacheln_je_band": len(cols) * len(rows), "bytes_je_band": [b for _, b in je_band]}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tif", type=Path, default=contract.OUT / "flaechenlabor.tif")
    ap.add_argument("--x", type=float, default=600000.0)
    ap.add_argument("--y", type=float, default=520000.0)
    ap.add_argument("--kante", type=float, default=20000.0)
    args = ap.parse_args(argv)
    import rasterio

    with rasterio.open(args.tif) as ds:
        namen = ds.descriptions
        c0, r0 = (int(v) for v in ~ds.transform * (args.x - args.kante / 2, args.y + args.kante / 2))
        n = int(round(args.kante / ds.transform.a))
    k = kopf(args.tif)
    tx, ty = -(-k["w"] // k["tw"]), -(-k["h"] // k["th"])
    print(f"Datei {k['groesse'] / 1e6:.1f} MB, Planar {k['planar']} (2 = Band-Interleave), "
          f"Kopfdaten bis Byte {k['kopf_ende']}, erste Kachel bei Byte {k['erste_kachel']}")
    for b in range(k["baender"]):
        s = sum(k["counts"][b * tx * ty : (b + 1) * tx * ty])
        print(f"  Band {b + 1} {namen[b]:15s} {s / 1e6:6.1f} MB")
    fk = fenster_kosten(k, c0, r0, n)
    gesamt = sum(fk["bytes_je_band"])
    print(f"Fenster {args.kante / 1000:g} km × {args.kante / 1000:g} km um ({args.x:g}, {args.y:g}): "
          f"{fk['kacheln_je_band']} Kacheln je Band")
    for b, by in enumerate(fk["bytes_je_band"]):
        print(f"  Band {b + 1} {namen[b]:15s} {by / 1e3:8.1f} kB")
    print(f"  Summe Kacheln {gesamt / 1e6:.2f} MB + Kopfdaten {k['kopf_ende'] / 1e3:.1f} kB "
          f"= {(gesamt + k['kopf_ende']) / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
