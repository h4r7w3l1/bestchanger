.DEFAULT_GOAL := help

# Windows: .venv/Scripts/python.exe, system interpreter "python".
# Linux and macOS: .venv/bin/python, system interpreter "python3" when it exists.
# Recipes are single commands so they run under sh and under cmd.exe.
ifeq ($(OS),Windows_NT)
SYS_PYTHON := python
VENV_PYTHON := .venv/Scripts/python.exe
ifneq (,$(findstring cmd.exe,$(SHELL))$(findstring CMD.EXE,$(SHELL)))
HELP_DONE := exit /b 0
else
HELP_DONE := true
endif
else
SYS_PYTHON := $(if $(shell command -v python3 2>/dev/null),python3,python)
VENV_PYTHON := .venv/bin/python
HELP_DONE := true
endif
PYTHON = $(if $(wildcard $(VENV_PYTHON)),$(VENV_PYTHON),$(SYS_PYTHON))

.PHONY: help venv install env up down logs migrate scan waf dns run local test image docker-run vercel vercel-prod

define HELP_TEXT
Bestchanger

Usage: make <target>

Setup
  venv           Create .venv and install requirements-dev.txt (Python 3.11+)
  install        Install requirements-dev.txt into the selected Python
  env            Write .env (keep secrets, fill empty DATABASE_URL and RUN_SECRET)

Local
  up             Start Postgres with docker compose and wait until healthy
  down           Stop the compose stack
  logs           Follow Postgres logs
  local          Start Postgres, write .env, then run the full scanner
  image          Build the bestchanger image
  docker-run     Build the image and run it on the database container network

Scanner
  migrate        Apply sql/schema.sql to DATABASE_URL
  scan           List stage (schema is applied first)
  waf            WAF and platform stage (schema is applied first)
  dns            DNS and ASN stage (schema is applied first)
  run            Apply schema, then scan, waf, and dns
  test           Run pytest

Vercel
  vercel         Deploy a preview with the Vercel CLI
  vercel-prod    Deploy to production (vercel --prod)

Vercel needs DATABASE_URL (Supabase pooler, port 6543, sslmode=require),
BESTCHANGE_API_KEY, and RUN_SECRET. Point DATABASE_URL at Supabase and
run make migrate once before the first scheduled call to /api/run.
endef

help:
	$(info $(HELP_TEXT))
	@$(HELP_DONE)

venv:
	$(SYS_PYTHON) -c "import sys; raise SystemExit('Python 3.11 or newer is required' if sys.version_info < (3, 11) else 0)"
	$(SYS_PYTHON) -m venv .venv
	$(VENV_PYTHON) -m pip install -r requirements-dev.txt

install:
	$(PYTHON) -c "import sys; raise SystemExit('Python 3.11 or newer is required' if sys.version_info < (3, 11) else 0)"
	$(PYTHON) -m pip install -r requirements-dev.txt

env:
	$(PYTHON) -m scanner env

up:
	docker compose up -d --wait

down:
	docker compose down

logs:
	docker compose logs -f db

migrate:
	$(PYTHON) -m scanner migrate

scan:
	$(PYTHON) -m scanner scan

waf:
	$(PYTHON) -m scanner waf

dns:
	$(PYTHON) -m scanner dns

run:
	$(PYTHON) -m scanner

local:
	$(MAKE) up
	$(PYTHON) -c "import sys; raise SystemExit('Python 3.11 or newer is required' if sys.version_info < (3, 11) else 0)"
	$(MAKE) env
	$(MAKE) run

test:
	$(PYTHON) -m pytest

image:
	docker build -t bestchanger .

docker-run: image up
	docker run --rm --env-file .env --network container:$(shell docker compose ps -q db) bestchanger

vercel:
	vercel

vercel-prod:
	vercel --prod
