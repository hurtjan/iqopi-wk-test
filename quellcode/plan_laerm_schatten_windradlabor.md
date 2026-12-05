# Plan: Lärm und Schattenwurf im Windradlabor

Stand 5.12.2026, Entwurf. Grundlage: eingefügter Formelplan (L95-Hintergrund,
ISO 9613-2 vereinfacht, NOAA-Sonnenstand, Worst-Case-Schatten) und der
bestehende Code im Windradlabor (`feat/windradlabor`). Alle Zahlenwerte sind
Startwerte und noch nicht gegen Quellen geprüft.

## 1. Was es schon gibt (darauf baut alles auf)

- Arbeitsgebiet ≤ 400 km², 25-m-Gitter, alles im Web Worker.
- Anlagen mit Koordinaten (V172, Nabe 150 m, D 172 m), Lock, Ertrag je Anlage.
- `flaechenlabor.tif`: `quellen`-Bits (Siedlung, Häuser im Grünen,
  Nicht-Wohn-Hüllen, Seilbahn-Gebäude, sonstige Gebäude) als 25-m-Raster,
  `hoehe_klasse25` (Höhe in 25-m-Stufen), `land`.
- `sandbox_wind.tif`: `hoehe` ×10 auf 100 m (genauer als die Höhenklasse).
- Exakte Distanztransformation (EDT) und Kreisregel für Abstandszonen.

Daraus folgt: Lärm und Schatten (ohne Hintergrund) brauchen **keine neuen
Daten**. Empfänger sind die Zellen mit Gebäude-Bits.

## 2. Bedienung

Im Windradlabor rechts Reiter: **Ertrag | Lärm | Schatten**.

- **Lärm:** Isolinien 35/40/45 dB(A) des Anlagenschalls, Empfängerzellen mit
  Ampel (Pegel gegen Richtwert der Kategorie), Liste der kritischsten
  Empfänger, je Anlage Beitrag am lautesten Empfänger.
- **Schatten:** Raster 50 m mit Linie 30 h/Jahr, Empfänger mit Ampel
  (h/Jahr, max. min/Tag), Klick auf Empfänger zeigt Kalender
  (Tag × Uhrzeit) und welche Anlagen beitragen.
- Neu rechnen bei jeder Änderung an den Anlagen (Lärm Millisekunden,
  Schatten unter 1 s).
- **Umkehrung** als Schalter je Reiter: „Flächen ausblenden, die dadurch
  ausfallen" (siehe 5.).

## 3. Lärm (Client)

Je Anlage i und Empfängerzelle c (Empfänger 4 m über Grund):

```
d   = √(Δx² + Δy² + (z_fuß,i + h_nabe − z_c − 4)²)
L_i = L_WA − 20·log10(d) − 11 − α·d + 3        α = 0,002 dB/m (G = 0, Interimsverfahren)
L   = 10·log10(Σ 10^(L_i/10))
```

- Culling: nur Zellen bis d_max, wo L_i > (kleinster Richtwert − 10 dB);
  bei 106 dB(A) etwa 4–6 km. Dazu wird das Rechengebiet um d_max über das
  Arbeitsgebiet hinaus erweitert (Empfänger außerhalb zählen auch).
- Optional 3 Oktavbänder statt eines α (genauer ab 2 km).
- Keine Geländeabschirmung (konservativ).

## 4. Schattenwurf (Client)

- Sonnentabelle (NOAA, 5-min-Schritte, h ≥ 3°, ca. 45.000 Einträge) einmal
  je Arbeitsgebiet für dessen Mittelpunkt, nach Azimut sortiert.
- Treffertest Worst Case (Rotorscheibe senkrecht zur Sonne), Reichweite
  d_max ≈ 540 · Blatttiefe (≈ 1,6–2 km).
- Je Empfänger ein Bitset über alle Zeitschritte (gleichzeitige Schatten
  nicht doppelt), daraus h/Jahr und max. min/Tag.
- Bewertung 30 h/Jahr und 30 min/Tag (astronomisch möglich).
- Später optional „real": × Sonnenscheinwahrscheinlichkeit je Monat ×
  Betrieb × Richtungsfaktor.

## 5. Umkehrung: welche Flächen fallen aus?

Gleiche Physik, andere Frage: „Wo darf **eine** Anlage gar nicht stehen?"

- **Lärm:** Für eine Einzelanlage gibt es je Empfängerkategorie einen
  Abstand d_L, ab dem L ≤ Richtwert − Reserve (Reserve z. B. 3 dB für
  Nachbaranlagen). Das ist eine normale Abstandszone um die Gebäude-Bits
  und läuft über die vorhandene EDT. Kann damit auch im **Flächenlabor**
  als Kriterium „Lärm (Einzelanlage)" erscheinen. Kumulation mehrerer
  Anlagen zeigt nur der Lärm-Reiter mit konkreten Anlagen.
- **Schatten:** Die Zone ist nicht rund (vor allem West/Ost/Nord der
  Häuser). Einmal je Breitengrad (Österreich: 2–3 Stück) eine Schablone
  rechnen: alle Versätze (dx, dy), an denen eine Anlage > 30 h am Haus
  erzeugt. Dann Gebäude-Bits mit dieser Schablone dilatieren.
- **Im Optimierer** wahlweise: (a) nur anzeigen, (b) harte Grenze
  (Platzierungen mit Überschreitung verboten), (c) Kosten: Anlage fährt
  schallreduziert / mit Abschaltung und verliert Ertrag.

## 6. Hintergrundgeräusch L95 (später, eigenes Paket)

Der eingefügte Plan (Wind am Boden mit TPI, Wald, Autobahn als
Linienquelle, Leq→L95 per Monte-Carlo, Kalibrierung) ist ein eigenes
Vorhaben im Produzenten (Python), Ausgabe als Raster (uint8, 0,25 dB) je
Windfall. Im Client dann nur `ΔL = 10·log10(1 + 10^((L_WEA − L95)/10))`.
Braucht: Messwerte zur Kalibrierung, Verkehrsdaten, Lärmkarten
(Lizenz prüfen). Erst nach 3–5 sinnvoll.

## 7. Phasen

| Phase | Inhalt | Neue Daten | Aufwand grob |
|---|---|---|---|
| A | Reiter Lärm + Schatten, Worst Case, Empfänger aus Gebäude-Bits | keine | 2–3 Tage |
| B | Umkehrung: Lärm-Abstand (EDT), Schatten-Schablone; Kriterium im Flächenlabor | keine | 1–2 Tage |
| C | Optimierer: Grenze oder Ertragsverlust durch reduzierten Betrieb | Betriebsmodi der Anlage | 1–2 Tage |
| D | realer Schatten (Sonnenschein) | Monatswerte GeoSphere | ½ Tag |
| E | L95-Hintergrund | Messungen, Verkehr, Lärmkarten | Wochen |

Tests: Schall gegen Handrechnung ISO 9613-2; Sonnenstand gegen NOAA-Rechner;
Schatten gegen ein veröffentlichtes Schattengutachten (Kalender vergleichen).

## 8. Entscheidungen

Getroffen bzw. vorgeschlagen:

- Läuft komplett im Client, im bestehenden Worker, ohne neue Datei (A–D).
- Worst Case zuerst, Hintergrund L95 zurückgestellt.
- Empfänger = Zellen mit Gebäude-Bits (25 m), kein eigener Gebäudedatensatz.
- Anlage bleibt V172; keine Typauswahl.

Offen:

1. **Richtwerte je Kategorie:** welche Zahlen (Nacht) für Siedlung, Häuser im
   Grünen, sonstige Gebäude? In Österreich je Land/Widmung verschieden
   (ÖAL-Richtlinie 3, ÖNORM S 5021); Quelle festlegen.
2. **Schallleistung der V172:** Datenblatt („eingeschränkte Weitergabe")
   oder öffentlicher Richtwert? Mit/ohne schallreduzierte Modi.
3. **Bewertung:** nur absoluter Richtwert, oder auch ΔL ≤ 3 dB gegen
   Hintergrund (dann braucht es Phase E oder einen festen Ersatzwert).
4. **Reserve** für die Einzelanlagen-Umkehrung (0, 3 oder 10·log10(N) dB).
5. **Umkehrung als Kriterium im Flächenlabor** (dann Teil des PR an David)
   oder nur im Windradlabor.
6. **Optimierer:** nur anzeigen, harte Grenze, oder Ertragsverlust.
7. **Empfänger außerhalb des Arbeitsgebiets:** Rand um d_max erweitern
   (mehr Ladezeit) oder nur Hinweis.
8. **Schatten:** nur astronomisch, oder auch „real" anzeigen; Blatttiefe der
   V172 als Annahme.
9. **Bestandsanlagen** in die Lärmsumme einrechnen (Vorbelastung) oder nicht.
