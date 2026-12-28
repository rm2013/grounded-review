PYTHON ?= python3
PORT ?= 8000
VENV := .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

.PHONY: setup seed-data check-data run frontend-build test eval learn rule-rollback dev-frontend

$(VENV)/bin/python:
	$(PYTHON) -m venv $(VENV)

setup: $(VENV)/bin/python
	@$(PY) -c "import sys; assert sys.version_info >= (3, 11), 'Python 3.11+ is required (found %s)' % sys.version.split()[0]"
	@$(PIP) install -q --upgrade pip
	@$(PIP) install -q -r requirements.txt
	@cd frontend && npm ci --silent
	@echo "Setup complete: Python dependencies and frontend packages installed (offline mock mode needs no API keys)."

seed-data:
	$(PY) scripts/seed_data.py

# Regenerate the benchmark in memory and compare against committed files and SHA256SUMS.
check-data:
	$(PY) scripts/seed_data.py --check

frontend-build:
	@cd frontend && npm run build

run: frontend-build
	$(PY) -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port $(PORT)

test:
	$(PY) -m pytest -q
	node --test frontend/src/evalSummary.test.js frontend/src/intervalMethods.test.js frontend/src/rulesEvidence.test.js frontend/src/chartLayout.test.js

eval:
	$(PY) scripts/eval.py

# Writes a timestamped run directory and reports/learn_latest.json.
# Live state is overwritten only with RESET=1, e.g. `make learn RESET=1`.
learn:
	$(PY) scripts/learn.py $(if $(RESET),--reset,) $(if $(THRESHOLD_CRITERION),--threshold-criterion $(THRESHOLD_CRITERION))

rule-rollback:
	@if [ -z "$(RULE)" ]; then echo "Usage: make rule-rollback RULE=DR-001"; exit 2; fi
	$(PY) scripts/rule_admin.py rollback --rule $(RULE)

dev-frontend:
	@cd frontend && npm run dev
