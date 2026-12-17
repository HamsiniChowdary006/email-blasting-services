PYTHON ?= python
PYTHONPATH := src
export PYTHONPATH

.PHONY: check test-e2e test-manual mutate run run-service

check:
	$(PYTHON) -m ruff format --check src tests tools
	$(PYTHON) -m ruff check src tests tools
	$(PYTHON) -m mypy
	$(PYTHON) -c "from importlinter.cli import lint_imports; raise SystemExit(lint_imports())"
	$(PYTHON) -m tools.checks.run
	$(PYTHON) -m pytest

test-e2e:
	$(PYTHON) -m tools.driver

test-manual:
	MAILER_LOAD_DOTENV=1 $(PYTHON) -m pytest -m manual tests/integration/test_ses_simulator_contract.py

mutate:
	@echo "Mutation testing is not configured for mutmut 3 yet."
	@exit 1

run:
	MAILER_LOAD_DOTENV=1 MAILER_GATEWAY=fake $(PYTHON) -m mailer

run-service:
	$(PYTHON) -m service
