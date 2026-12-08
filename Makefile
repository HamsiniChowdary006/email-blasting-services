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

mutate:
	@echo "Mutation testing is not configured for mutmut 3 yet."
	@exit 1

run:
	MAILER_LOAD_DOTENV=1 MAILER_GATEWAY=fake $(PYTHON) -m mailer
