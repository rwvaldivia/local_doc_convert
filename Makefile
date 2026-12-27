SHELL := /bin/sh

PYTHON ?= python3
VENV ?= .venv
VENV_PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
# Uses the graphical password prompt only when one is configured.
SUDO ?= $(if $(SUDO_ASKPASS),sudo -A,sudo)

-include .env

HOST ?= 127.0.0.1
PORT ?= 5000

.PHONY: help full-install install-system install-python venv env start run test

help:
	@printf '%s\n' \
		'Local Doc Convert: available commands' \
		'  make full-install    Install system tools and Python packages, create .env' \
		'  make install-python  Install only the Python packages, in $(VENV)' \
		'  make start           Start the app on HOST:PORT from .env' \
		'  make test            Run the tests'

full-install:
	$(MAKE) install-system
	$(MAKE) env
	$(MAKE) install-python

install-system:
ifeq ($(shell uname -s),Darwin)
	brew install python poppler
	brew install --cask libreoffice calibre
else
	@command -v apt-get >/dev/null || { \
		printf '%s\n' 'Automatic setup supports Debian/Ubuntu and macOS. See README.md for other systems.' >&2; \
		exit 1; \
	}
	$(SUDO) apt-get update
	$(SUDO) apt-get install -y python3 python3-venv python3-pip \
		libreoffice-writer libreoffice-calc libreoffice-impress \
		poppler-utils calibre fonts-noto-core fonts-noto-cjk
endif

install-python: venv
	$(PIP) install -r requirements.txt

venv:
	@if [ -x "$(VENV_PYTHON)" ] && [ -x "$(PIP)" ]; then \
		printf '%s\n' 'Virtual environment $(VENV) already exists.'; \
	else \
		$(PYTHON) -m venv $(VENV) || { \
			printf '%s\n' 'Could not create the virtual environment. Install python3-venv or run make full-install.' >&2; \
			exit 1; \
		}; \
	fi

env:
	@if [ -f .env ]; then \
		printf '%s\n' '.env already exists; keeping the current settings.'; \
	else \
		cp .env.example .env; \
		printf '%s\n' '.env created from .env.example.'; \
	fi

start: env install-python
	HOST="$(HOST)" PORT="$(PORT)" $(VENV_PYTHON) app.py

run: start

test: install-python
	$(VENV_PYTHON) -m unittest discover -s tests -v
