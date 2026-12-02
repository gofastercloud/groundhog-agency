.PHONY: verify fmt test

UV ?= uv

verify:  ## lint, type-check and test (must be green before any PR)
	$(UV) run ruff format --check .
	$(UV) run ruff check .
	pyright --pythonpath .venv/bin/python
	$(UV) run pytest -q

fmt:
	$(UV) run ruff format .
	$(UV) run ruff check --fix .
