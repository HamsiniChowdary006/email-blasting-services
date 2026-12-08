PYTHON ?= python
PYTHONPATH := src
export PYTHONPATH

.PHONY: check test-e2e mutate run

check:
	$(PYTHON) -m ruff format --check src tests tools
	$(PYTHON) -m ruff check src tests tools
	$(PYTHON) -m mypy
	$(PYTHON) -c "from importlinter.cli import lint_imports; raise SystemExit(lint_imports())"
	$(PYTHON) -m tools.checks.run
	$(PYTHON) -m pytest

test-e2e:
	@echo "End-to-end driver is not implemented yet."

ifeq ($(OS),Windows_NT)
mutate:
	@echo "Run in WSL: python -m mutmut run --paths-to-mutate src/mailer/domain/scheduler.py --tests-dir tests/unit"
	@exit 1
else
mutate:
	$(PYTHON) -m mutmut run --paths-to-mutate src/mailer/domain/scheduler.py --tests-dir tests/unit
endif

run:
	@echo "Application runtime is not implemented yet."
