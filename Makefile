sources = netbox_zabbix_sync_plugin

.PHONY: test format lint typecheck unittest pre-commit clean sync
test: format lint typecheck unittest

sync:
	uv sync --dev

format:
	uv run ruff check --select I --fix $(sources) tests
	uv run ruff format $(sources) tests

lint:
	uv run ruff check $(sources) tests

typecheck:
	uv run ty check $(sources)

unittest:
	uv run pytest tests

pre-commit:
	uv run pre-commit run --all-files

clean:
	rm -rf *.egg-info
	rm -rf .tox dist site
