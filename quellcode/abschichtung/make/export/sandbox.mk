# make/export/sandbox.mk — Produkte für das Labor im Winddashboard
#
# Siehe docs/schnittstelle/sandbox.md. Liest out/abschichtung.tif (+ Manifest),
# die Bundeslandmaske aus derived/prep/admin/, für den Wind die Kopien unter
# data/windkraft/ (ERA5-GRIB, Global Wind Atlas) und data/gelaende/DGM_R25.tif.
#
#   make export-sandbox          out/sandbox.tif + out/sandbox.json
#   make export-sandbox-wind     out/sandbox_wind.tif + out/windrosen.json
#   make sandbox-paritaet        Labor-Rechnung gegen die Referenzbänder

.PHONY: export-sandbox export-sandbox-wind sandbox-paritaet
export-sandbox:
	$(PYTHON) -m pipeline.export.sandbox

export-sandbox-wind:
	$(PYTHON) -m pipeline.export.sandbox_wind
	$(PYTHON) -m pipeline.export.windrosen

sandbox-paritaet:
	$(PYTHON) -m tools.sandbox_paritaet

# Flächenlabor: ein Produkt (TIF + JSON) mit allem, was das Dashboard-Labor
# liest; nicht Teil des Zenodo-Pakets. Siehe docs/schnittstelle/flaechenlabor.md.
#   make export-flaechenlabor    out/flaechenlabor.tif, out/flaechenlabor_gelaende.tif, .json
.PHONY: export-flaechenlabor
export-flaechenlabor:
	$(PYTHON) -m pipeline.export.flaechenlabor
