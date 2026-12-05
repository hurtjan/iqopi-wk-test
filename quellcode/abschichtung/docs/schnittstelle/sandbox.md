# Schnittstelle Labor (Sandbox)

> **Abgelöst für das Flächenlabor** durch `out/flaechenlabor.tif`,
> `flaechenlabor_gelaende.tif` + `.json` (`docs/schnittstelle/flaechenlabor.md`). Das Dashboard liest
> `sandbox.tif`, `sandbox_pd.tif` und `sandbox.json` nicht mehr; sie bleiben
> vorerst erzeugbar. Weiter gültig sind `sandbox_wind.tif`/`.json` und
> `windrosen.json` (später Windradlabor). `make sandbox-paritaet` prüft jetzt
> `flaechenlabor.tif`.

Produkte für die Route `/labor` im Winddashboard (Branch `feat/sandbox`). Das
Labor rechnet die Abschichtung in einem kleinen Arbeitsgebiet im Browser neu
und platziert dort Windräder. Es liest die Dateien per HTTP-Range; der Server
muss Range-Anfragen können.

| Datei | Erzeugt von | Inhalt |
|---|---|---|
| `out/sandbox.tif` | `make export-sandbox` (`pipeline/export/sandbox.py`) | 5 × uint16, 25 m, Gitter des Haupt-TIF, COG 512er-Kacheln: `quellen`, `fest`, `land`, `referenz`, `hoehe_klasse25` |
| `out/sandbox_pd.tif` | ebenda | 1 × uint16, 25 m: `pd150_w` Windleistungsdichte 150 m in W/m² (gerundet), 0 = keine Daten |
| `out/sandbox.json` | ebenda | Bit-Belegung, Abstände, Georeferenz, Prüfsumme des Quell-TIF |
| `out/sandbox_wind.tif` | `make export-sandbox-wind` (`pipeline/export/sandbox_wind.py`) | 4 × uint16 skaliert (0 = keine Daten), 100 m, bündig mit dem 25-m-Gitter: `weibull_a` ×100, `weibull_k` ×1000, `hoehe` ×10, `hang_pct` ×100 |
| `out/sandbox_wind.json` | ebenda | Skalen je Band (`skalen`), Georeferenz |
| `out/windrosen.json` | ebenda (`pipeline/export/windrosen.py`) | je ERA5-Zelle (0,25°) 36 Sektoren: Häufigkeit, Geschwindigkeitsverhältnis |

## Bänder von `sandbox.tif`

Die Belegung steht verbindlich in `sandbox.json`; hier zur Übersicht.

- **quellen** (editierbar, Abstand im Browser): Bit 0 Siedlung (Band 1),
  1 Häuser im Grünen (Band 34, 750 m), 2 Nicht-Wohn-Hüllen (Band 8, 25 m),
  3 Seilbahn-Gebäude (Band 10, 50 m), 4 sonstige Gebäude (Band 12, 25 m).
- **fest** (je Kriterium abschaltbar): 0 HiG-Zonen NÖ (Band 6), 1 Autobahn,
  2 Landesstraße, 3 Bahn, 4 Seilbahn, 5 Militär, 6 Flughafen, 7 Anflug,
  8 Freileitung, 9 Schutzgebiete, 10 Hang, 11 Höhe, 12 Wind, 13 Wasser,
  14 amtliche Windzonen (nur Info).
- **land**: Bundesland 1–9 in der Reihenfolge von `bundesland_masken.parquet`,
  0 außerhalb. Für die Grenzregel des Siedlungsabstands und als Staatsgebiet.
- **referenz**: Ergebnis des Produzenten für den Paritätstest und die Anzeige
  „Unterschied zur Vorgabe": 0 Restfläche roh (Band 30), 1 Siedlungsabstand,
  2 HiG-Zone, 3–5 Gebäudezonen, 6 alle Ausschlüsse, 7 Restfläche ≥ 10 ha.

- **hoehe_klasse25**: Höhenklasse `floor(dgm / 25 m)` aus dem prep-DGM, 0 = kein DGM.

Die Windleistungsdichte in 150 m (`derived/prep/gelaende/wind_pd_150.tif`)
steht wegen der Größe in `sandbox_pd.tif` (`pd150_w = round(pd)`, W/m²).

`sandbox_wind.tif` speichert alle Bänder als `round(wert · skala)` in uint16;
gültige Werte sind mindestens 1, 0 heißt keine Daten. Skalen stehen in
`sandbox_wind.json` und als Band-Tag `skala`. Weibull k liegt in
inneralpinen Tälern teils unter 1.

Der **Hang** steht nicht in `sandbox.tif`, sondern in `sandbox_wind.tif`
Band 4 `hang_pct` (÷ 100): Prozent je 100-m-Block, genau `slope_100_pct` des
Produzenten (`pipeline.kern.abschichtung_common.slope_100_percent`; Blöcke ab
Gitterursprung, unten/rechts aufgefüllt, also dieselben Zellen wie das
100-m-Raster). Der Produzent wiederholt diesen Wert auf die 4 × 4 25-m-Zellen.

Schwellen im Labor (`sandbox.json`: `hoehe_max_m`, `hoehe_klasse_m` 25,
`hang_max_grad`, `wind_min_w_m2`, `pd_datei`, `pd_skala` 1):

- Hang ausgeschlossen, wenn `hang_pct > tan(grad) · 100` und DGM vorhanden.
- Höhe ausgeschlossen ab `klasse ≥ T / 25`, also `dgm ≥ T` (Schritte 25 m).
  Der Produzent schließt `dgm > T` aus; Zellen mit genau `dgm = T` weichen ab.
  Bei der Vorgabe 2.500 m nimmt das Labor deshalb Bit 11 von `fest`.
- Wind ausgeschlossen, wenn `pd150_w = 0` (keine Daten) oder `pd < min`.

Die Bestandsanlagen (Band 33, lizenzierte Standortdatei) sind bewusst nicht
enthalten; das Labor nimmt Bestandsanlagen aus OpenStreetMap.

## Rechenregel und Parität

Zone = Zellen mit `dx² + dy² ≤ (Abstand / 25 m)²` zur nächsten Quellzelle,
wie der Kreiskern in `pipeline/kern/distance_engine.py`. Siedlung mit
Grenzregel: Abstand je Herkunftsland innerhalb dieses Landes, außerhalb
`min(Abstand, 1000 m)`.

`make sandbox-paritaet` rechnet sechs 20-km-Fenster nach. Stand 2026-12-04
(TIF `varianten-55`): Restfläche roh in allen Fenstern zellgenau gleich;
Siedlungsabstand 13 Zellen Abweichung an der Grenze NÖ/Burgenland, alle
Ausschlüsse 90 Zellen im Innviertel außerhalb des Staatsgebiets (dort keine
Restfläche).
