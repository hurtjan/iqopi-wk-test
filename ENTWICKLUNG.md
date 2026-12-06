# Entwicklung

Dieses Repo ist gleichzeitig die gebaute Testseite (GitHub Pages, Wurzel) und
der Einstieg für die Entwicklung.

```bash
git clone --recursive https://github.com/hurtjan/iqopi-wk-test.git
```

| Ordner | Inhalt |
|---|---|
| `winddashboard/` | Submodul: Fork [hurtjan/winddashboard](https://github.com/hurtjan/winddashboard), Branch `static-base` |
| `abschichtung/` | Submodul: Produzent [hurtjan/windkraft-oe-abschichtung](https://github.com/hurtjan/windkraft-oe-abschichtung), `main` |
| `quellcode/` | Code-Auszüge (Labor, Lärm/Schatten) und Plan; wird abgelöst, sobald alles in den Branches der Submodule liegt |
| Rest (`_app/`, `tiles/`, `data/`, `labor-data/`, `flaechenlabor-pr/` …) | gebaute Testseite |

Branches im Fork: `feat/flaechenlabor`, `feat/windradlabor` (beide auch bei
David), `static-base` (nur Testseite: statischer Build, Kachel-Skripte,
Upload-Skripte), `static-flaechenlabor` (Vorschau nur Flächenlabor).

Wie alles zusammenpasst, Abläufe und Skripte:
[`winddashboard/docs/testseite.md`](https://github.com/hurtjan/winddashboard/blob/static-base/docs/testseite.md).

Kurz:

- Entwickeln in Branches der Submodule; fertige Funktionen als Branch/PR an David.
- Kacheln neu: `winddashboard/scripts/static/build_static.sh tiles` (braucht `abschichtung/out`).
- Geplant: Daten in eigenes Repo `iqopi-wk-data` (`publish_data.sh`, ein Commit),
  Seiten über `publish_site.sh` in Branch `gh-pages`. Bis dahin liegt die
  Seite samt Daten hier in `main`.
- Nie die lizenzierte Windrad-Datei verwenden; Bestandsanlagen nur aus OSM.
  Die jetzigen Kacheln zählen `n_existing_turbines` noch aus der lizenzierten
  Datei und werden beim nächsten Neubau (am Server) ersetzt.
