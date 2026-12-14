.PHONY: help check check-fast test lint dev web openapi codegen scope clean install install-dev

# Cross-platform venv layout: Windows venvs use Scripts/ and .exe suffixes.
ifeq ($(OS),Windows_NT)
  VENV_BIN := .venv/Scripts
  EXE := .exe
else
  VENV_BIN := .venv/bin
  EXE :=
endif

PYTHON ?= $(VENV_BIN)/python$(EXE)
PYTEST ?= $(VENV_BIN)/pytest$(EXE)
RUFF   ?= $(VENV_BIN)/ruff$(EXE)
MYPY   ?= $(VENV_BIN)/mypy$(EXE)

help:
	@echo "CrowdSight Engineering Makefile"
	@echo "  make install     - Install the service runtime into .venv"
	@echo "  make install-dev - Install service + dev/test/type tooling into .venv"
	@echo "  make check       - Full verification matrix (mirrors CI)"
	@echo "  make check-fast  - Fast checks only (lint, types, tests, typecheck)"
	@echo "  make test        - Backend pytest suite with coverage report"
	@echo "  make lint        - Ruff linter and semantic invariant checker"
	@echo "  make scope       - Show which checks the current diff needs"
	@echo "  make dev         - Start FastAPI backend development server"
	@echo "  make web         - Start Vite frontend development server"
	@echo "  make openapi     - Export OpenAPI spec to contracts/app-v1/openapi.json"
	@echo "  make codegen     - Regenerate the web TypeScript API client"
	@echo "  make clean       - Remove cache and temporary test artifacts"

install:
	$(PYTHON) -m pip install -e ".[service]"

install-dev:
	$(PYTHON) -m pip install -e ".[service,dev]"

# Delegate to the single verify entrypoint so local and CI cannot drift.
check:
ifeq ($(OS),Windows_NT)
	pwsh -NoProfile -File scripts/ai/verify.ps1 -Full
else
	bash scripts/ai/verify.sh --full
endif

check-fast:
ifeq ($(OS),Windows_NT)
	pwsh -NoProfile -File scripts/ai/verify.ps1 -Fast
else
	bash scripts/ai/verify.sh --fast
endif

test:
	$(PYTEST) --cov=src/crowdsight/service --cov-report=term-missing --cov-report=html

lint:
	$(RUFF) check src/crowdsight/service tests
	$(PYTHON) scripts/semantic_lint.py

scope:
	$(PYTHON) scripts/ai/changed_scope.py

dev:
	$(PYTHON) -m uvicorn crowdsight.service.api.app:app --reload --host 127.0.0.1 --port 8001

web:
	cd web && pnpm run dev

openapi:
	$(PYTHON) scripts/export_openapi.py

codegen:
	cd web && pnpm codegen:api

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache htmlcov .coverage
