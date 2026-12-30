# Shortcuts. Run `make help` for the list.
PY ?= .venv/bin/python

help:            ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed 's/:.*##/\t/'

setup:           ## venv with every optional dependency
	python3 -m venv .venv && .venv/bin/pip install -r requirements-extras.txt

up:              ## start MinIO (loopback only)
	docker compose up -d

down:            ## stop MinIO (data volume kept)
	docker compose down

labs:            ## every lab against MinIO, writes results.json
	$(PY) run_all.py --json results.json

moto:            ## every lab against the moto stand-in
	$(PY) run_all.py --moto --json results.json

test:            ## pytest on moto
	$(PY) -m pytest tests -q

live:            ## pytest against MinIO
	LABS_LIVE=1 $(PY) -m pytest tests -q

guide: labs      ## rebuild index.html from a real run
	$(PY) tools/build_guide.py results.json

.PHONY: help setup up down labs moto test live guide
