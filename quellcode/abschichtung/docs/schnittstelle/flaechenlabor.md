# Schnittstelle Flächenlabor

Vertrag zwischen Produzent und der Route `/labor` im Winddashboard
(Flächenlabor). Das Dashboard liest **nur** `out/flaechenlabor.tif`,
`out/flaechenlabor_gelaende.tif` und `out/flaechenlabor.json`; die älteren Dateien `sandbox.tif`, `sandbox_pd.tif`
und `sandbox.json` (`make export-sandbox`) bleiben vorerst erzeugbar, sind aber
nicht mehr Teil des Vertrags.

Das Produkt ist **nicht Teil des Zenodo-Pakets** (siehe
`docs/betrieb/weitergabe.md`). `out/abschichtung.tif` bleibt unverändert.

| Datei | Erzeugt von | Inhalt |
|---|---|---|
| `out/flaechenlabor.tif` | `make export-flaechenlabor` (`pipeline/export/flaechenlabor.py`) | 5 × uint16, 25 m, EPSG:31287, Gitter des Haupt-TIF: `quellen`, `fest`, `land`, `referenz`, `hoehe_klasse25` (50,3 MB) |
| `out/flaechenlabor_gelaende.tif` | ebenda | 2 × uint16, gleiches Gitter: `hang`, `pd` (58,6 MB) |
| `out/flaechenlabor.json` | ebenda | Bandliste, Skalen, Bit-Belegung, Abstände, Länder, Schwellen, Georeferenz, Prüfsumme des Quell-TIF |

Für Stufe 2 (Windradlabor) bleiben `out/sandbox_wind.tif`/`.json` und
`out/windrosen.json` (`make export-sandbox-wind`) unverändert; siehe
`docs/schnittstelle/sandbox.md`.

Das Produkt ist auf zwei Dateien verteilt, weil manche Hoster höchstens
100 MB je Datei annehmen (zusammen 108,9 MB). Die JSON nennt die Bänder der
Hauptdatei in `baender` und die zweite Datei unter
`zusatz: [{"datei": "flaechenlabor_gelaende.tif", "baender": ["hang", "pd"]}]`.

## Dateiaufbau

Klassisches GeoTIFF (kein BigTIFF), Little Endian, Kacheln 512 × 512,
DEFLATE mit Prädiktor 2, **Band-Interleave** (PlanarConfiguration = 2: jede
Kachel enthält genau ein Band), keine Übersichten, kein NoData-Tag. Die
Kopfdaten (IFD, Kachel-Offsets und -Längen) stehen am Dateianfang vor der
ersten Kachel, sodass ein Leser wie geotiff.js mit einer Anfrage für den Kopf
und je Band einer Anfrage je Kachelgruppe auskommt. Der Server muss
HTTP-Range können.

Lesekosten messen: `python -m tools.flaechenlabor_lesekosten` (Größe je Band,
Kacheln und Bytes für ein Fenster, `--tif` je Datei). Fenster 20 × 20 km
(400 km², Weinviertel): je Band 6 Kacheln; Hauptdatei 0,33 MB Kacheln +
54 kB Kopf, Geländedatei 0,43 MB + 22 kB Kopf, zusammen rund 0,83 MB.

## Bänder

Das Dashboard greift **nach Name** zu: Band *i* (1-basiert) der Hauptdatei
ist `baender[i-1]`, Band *i* einer Zusatzdatei `zusatz[j].baender[i-1]`. Werte mit Skala: `wert = gespeichert × skalen[name]`;
gespeichert 0 heißt immer „keine Daten" (gültige Werte sind mindestens 1).

| Name | Inhalt | Skala |
|---|---|---|
| `quellen` | Bit je editierbarer Quellfamilie (`quellen` in der JSON) | – |
| `fest` | Bit je festem Kriterium (`fest`), je Kriterium abschaltbar | – |
| `land` | Bundesland 1–9 (`laender`), 0 außerhalb | – |
| `referenz` | Ergebnisbits des Produzenten (`referenz`) | – |
| `hoehe_klasse25` | `floor(dgm / 25 m)` aus dem prep-DGM | 25 (m) |
| `hang` | Hangneigung in Prozent × 100 je 100-m-Block | 0.01 (%) |
| `pd` | Windleistungsdichte 150 m, `round(pd / 5)` | 5 (W/m²) |

- **quellen**: Bit 0 Siedlung, 1 Häuser im Grünen (750 m), 2 Nicht-Wohn-Hüllen
  (25 m), 3 Seilbahn-Gebäude (50 m), 4 sonstige Gebäude (25 m).
- **fest**: 0 HiG-Zonen NÖ, 1 Autobahn, 2 Landesstraße, 3 Bahn, 4 Seilbahn,
  5 Militär, 6 Flughafen, 7 Anflug, 8 Freileitung, 9 Schutzgebiete, 10 Hang,
  11 Höhe, 12 Wind, 13 Wasser, 14 amtliche Windzonen (nur Info,
  `ausschluss: false`).
- **referenz**: 0 Restfläche roh, 1 Siedlungsabstand, 2 HiG-Zone, 3–5
  Gebäudezonen, 6 alle Ausschlüsse, 7 Restfläche ≥ 10 ha.
- **hang**: genau `slope_100_percent` des Produzenten
  (`pipeline/kern/abschichtung_common.py`; Blöcke ab Gitterursprung,
  unten/rechts aufgefüllt), auf die 4 × 4 Zellen jedes Blocks wiederholt;
  0 wo kein DGM.
- **pd**: aus `derived/prep/gelaende/wind_pd_150.tif` (Global Wind Atlas).

Die Bestandsanlagen (lizenzierte Standortdatei) sind nicht enthalten.

## JSON-Schlüssel (`flaechenlabor.json`)

`schema`, `produkt` (`"flaechenlabor"`), `weitergabe`
(`"nur Labor, nicht Zenodo"`), `quelle_tif`, `quelle_sha256` (erste 12
Hex-Zeichen von SHA-256 über `abschichtung.tif`), `band_schema`, `crs`,
`pixel_m`, `width`, `height`, `origin` ([x, y] der linken oberen Ecke),
`dtype`, `nodata` (0), `baender`, `zusatz`, `skalen` (`hoehe_klasse25` 25, `hang` 0.01,
`pd` 5), `quellen` / `fest` / `referenz` (Listen mit `bit`, `key`, `band`,
dazu `abstand_m`, `label` bzw. `gruppe`, `label`, `ausschluss`), `laender`
(Code → Name), `siedlung_abstand_je_land`, `siedlung_abstand_grenze_m`,
`abstand_regel`, `hoehe_max_m`, `hang_max_grad`, `wind_min_w_m2`,
`skalen_regel`, `gelaende_regel`, `wind_regel`, `min_flaeche_ha`.

## Rechenregeln

- **Zone**: Zellen mit `dx² + dy² ≤ (Abstand / pixel_m)²` zur nächsten
  Quellzelle, wie der Kreiskern in `pipeline/kern/distance_engine.py`.
  Siedlung mit Grenzregel: Abstand je Herkunftsland innerhalb dieses Landes,
  außerhalb `min(Abstand, siedlung_abstand_grenze_m)`.
- **Höhe** (Schwelle T): ausgeschlossen, wenn `hoehe_klasse25 > 0` und
  `hoehe_klasse25 × 25 ≥ T`. Der Produzent schließt `dgm > T` aus.
- **Hang** (Schwelle G Grad): ausgeschlossen, wenn `hang > 0` und
  `hang × 0.01 > tan(G) · 100`.
- **Wind** (Schwelle W): ausgeschlossen, wenn `pd = 0` oder `pd × 5 < W`.
- Bei den Vorgabeschwellen (`hoehe_max_m`, `hang_max_grad`,
  `wind_min_w_m2`) nimmt das Labor die festen Bits 10–12, damit das Ergebnis
  zellgenau dem Produzenten entspricht; die Rohwerte dienen nur zum
  Verschieben der Schwellen.

## Parität

`make sandbox-paritaet` (`tools/sandbox_paritaet.py`) rechnet sechs
20-km-Fenster aus den beiden Dateien nach (Summe der Fenster: Hang 0, Höhe 0
— keine Zelle über 2 500 m in den Fenstern —, Wind 7 036 von 823 764). Stand 2026-12-05 (TIF
`varianten-55-dez-2026`, `quelle_sha256` `7def042e84ad`):

- Restfläche roh in allen Fenstern zellgenau gleich; Siedlungsabstand 13
  Zellen Abweichung an der Grenze NÖ/Burgenland; alle Ausschlüsse 90 Zellen
  im Innviertel außerhalb des Staatsgebiets.
- Rohwerte bei Vorgabeschwellen gegen die festen Bits, ganz Österreich
  (`land > 0`): Höhe 2 Zellen (dgm genau 2 500 m), Hang 208 von 56,5 Mio.
  ausgeschlossenen Zellen (Rundung auf 0,01 % an der Schwelle), Wind
  498 360 von 26,2 Mio. (5-W/m²-Schritte: Zellen mit 157,5 ≤ pd < 159,5
  werden als 160 gespeichert und gelten im Labor nicht als zu windschwach).
