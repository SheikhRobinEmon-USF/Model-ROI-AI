.PHONY: install test studio api api-local demo web check-web screenshots suite-check suite-export suite-build

# Path to a Hospital Ops Copilot checkout and its Python, used only to export a new snapshot.
HOC ?= ../Hospital-Ops-Copilot
HOC_PYTHON ?= $(HOC)/.venv/bin/python

install:         ## install the package with development tools
	pip install -e ".[dev]"

test:            ## offline tests: no network, no models
	python -m pytest -q

studio:          ## check Ollama, set up a virtual environment and open the studio
	python scripts/start_local.py

api:             ## offline mock API
	python -m uvicorn modelroi.api.main:app

api-local:       ## studio API with local inference on port 8598 (for check-web and screenshots)
	MODELROI_ENABLE_LOCAL=true python -m uvicorn modelroi.api.main:app --port 8598

demo:            ## Streamlit preview
	python -m streamlit run src/modelroi/ui/Home.py

web:             ## rebuild the studio bundle in web/dist
	cd web && npm ci && npm run build

check-web:       ## browser checks at 1280, 390 and 320 px (needs api-local and Playwright)
	python web/check_browser.py

screenshots:     ## regenerate docs/images from sample data (needs api-local and Playwright)
	python web/capture_screens.py

suite-check:     ## fail if the frozen Hospital Ops suite differs from its snapshot or pinned hash
	python scripts/build_hospital_ops_suite.py --check

suite-export:    ## export a new Hospital Ops snapshot (run from a clean Hospital Ops checkout)
	$(HOC_PYTHON) scripts/export_hospital_ops_snapshot.py --source $(HOC)

suite-build:     ## rebuild cases.jsonl and manifest.json from the snapshot
	python scripts/build_hospital_ops_suite.py
