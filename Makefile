PYTHON ?= .venv/bin/python
export COURIER ?= $(abspath $(PYTHON)) -m scitex_courier

.PHONY: help install test lint docs examples

help:
	@echo "make install | test | lint | docs | examples"

install:
	uv venv --allow-existing .venv
	uv pip install --python .venv/bin/python -e . --group dev --group docs

test:
	$(PYTHON) -m pytest

lint:
	$(PYTHON) -m ruff check src tests
	$(PYTHON) -m ruff format --check src tests

docs:
	$(PYTHON) -m sphinx -W -b html -d docs/sphinx/_build docs/sphinx src/scitex_courier/_sphinx_html

examples:
	./examples/00_run_all.sh
