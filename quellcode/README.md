# Quellcode zum Labor (Entwurf)

Nur der Code, der für das Flächen- und Windradlabor neu ist oder geändert
wurde. Kein vollständiges Repo, keine Daten. Die Testseite selbst ist der
gebaute Stand im Wurzelordner dieses Repos.

| Ordner | Herkunft | Inhalt |
|---|---|---|
| `winddashboard/` | Dashboard ([klimadashboard/winddashboard](https://github.com/klimadashboard/winddashboard)), Branch `feat/windradlabor` (enthält `feat/flaechenlabor`) | neue und geänderte Dateien, gleiche Pfade wie im Repo |
| `abschichtung/` | Produzent der Ausschlussflächen (Python), Branch `feat/sandbox` | Export der Labor-Dateien (`out/`) |
| `plan_laerm_schatten_windradlabor.md` | — | Plan: Lärm und Schattenwurf im Windradlabor |
| `statische-testseite.patch`, `svelte.config.static.js`, `winddashboard/src/lib/config/staticTiles.ts` | — | Anpassungen, mit denen diese statische Testseite gebaut wird (adapter-static, PMTiles) |

## Wie die Teile zusammenpassen

```
abschichtung (Python)                       winddashboard (SvelteKit)
─────────────────────                       ─────────────────────────
abschichtung.tif (55 Bänder)
  └─ make export-flaechenlabor ──► out/flaechenlabor.tif          ┐
     pipeline/export/flaechenlabor.py   flaechenlabor_gelaende.tif├─► Hosting mit HTTP-Range
                                        flaechenlabor.json        │   (PUBLIC_LABOR_DATA_BASE,
  └─ make export-sandbox-wind ───► out/sandbox_wind.tif/.json     │    leer = /labor-data)
     pipeline/export/sandbox_wind.py    windrosen.json            ┘
     pipeline/export/windrosen.py                │
                                                 ▼
                                   src/lib/labor/data.ts  liest per Range nur das Rechteck
                                   src/lib/labor/worker/   rechnet im Web Worker:
                                     core/   Abstände (EDT), Schwellen, Flächen  → Flächenlabor
                                     wind/   Ertrag, Nachlauf, Abstände, Optimierung → Windradlabor
                                   src/lib/labor/ui/       Oberfläche, Karte (MapLibre)
                                   src/routes/flaechenlabor/  Route /flaechenlabor
```

- **Flächenlabor:** rechnet die Ausschlussflächen des Produzenten für ein
  Rechteck (≤ 400 km²) mit geänderten Abständen und Kriterien neu. Bei
  Standardwerten ist das Ergebnis zellgenau gleich (`tools/sandbox_paritaet.py`).
- **Windradlabor:** setzt auf den Flächen Anlagen (V172), rechnet Ertrag mit
  Windrose (ERA5) und Nachlauf, optimiert den Überschuss. Liest zusätzlich
  `sandbox_wind.*` und `windrosen.json`.
- In Davids bestehende Dateien greift der Code nur an wenigen Stellen ein
  (`Map.svelte`, `MapControlPanel.svelte`, Layouts, `mapExport.ts`,
  `scripts/stage_static_data.py`, `PIPELINE.md`).
- Hintergrund und Designentscheidungen: `winddashboard/docs/flaechenlabor.md`;
  Datenvertrag: `abschichtung/docs/schnittstelle/flaechenlabor.md`.
- Lärm/Schatten (Plan) bauen auf denselben Teilen auf: Gebäude-Bits aus
  `flaechenlabor.tif` als Empfänger, Höhe aus `hoehe_klasse25`, Rechnung im
  bestehenden Worker, Umkehrung über die vorhandene Abstandsrechnung.

## Windradlabor: Reiter Lärm und Schatten (Entwurf)

Neu im Windradlabor sind die Reiter **Lärm** und **Schatten**. Beide rechnen im
bestehenden Worker ein Feld je Zelle (Lärm nach Interimsverfahren mit Bestand,
Schatten mit Sichtprüfung, Gebäude als Empfänger) und zeigen es als Ebene und
Zusammenfassung. Code: `winddashboard/src/lib/labor/wind/impact/`
(`noise.ts`, `shadow.ts`, `sun.ts`, `field.ts`, `contour.ts`) und die
Oberfläche `ui/NoisePanel.svelte`, `ui/ShadowPanel.svelte`, `ui/ImpactPanel.svelte`,
`ui/impactLayer.ts`. Beschreibung: `winddashboard/docs/windradlabor-laerm-schatten.md`.
Modellrechnung für Tests, keine Gutachten.


**Stand 6.12.2026:** Der vollständige, aktuelle Code des Windradlabors (Lärm, Schatten, Hintergrund L95, Muster setzen) liegt im Submodul `winddashboard/` (Fork-Branch `feat/laerm-schatten`); die Auszüge hier sind älter.
