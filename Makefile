PY ?= .venv/bin/python

.PHONY: check test compile

check: compile test

compile:
	$(PY) -m compileall -q src app

test:
	$(PY) -m pytest -q unit_tests
