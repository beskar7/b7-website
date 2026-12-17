# Copyright (c) 2026 beskar7 Contributors
# SPDX-License-Identifier: Apache-2.0

.PHONY: help install clone-beskar7 clone-design sync-design generate-crds diagrams build build-strict serve check clean

include tools/tool-versions.env

BESKAR7_REPO    ?= https://github.com/beskar7/beskar7.git
BESKAR7_DIR     ?= beskar7
# Release of beskar7 the docs describe. Never a branch: unreleased behaviour must not reach the site.
BESKAR7_VERSION ?= $(shell tr -d '[:space:]' < BESKAR7_VERSION)
DESIGN_REPO     ?= https://github.com/beskar7/design.git
DESIGN_DIR      ?= design
# Commit of the design system the site's tokens, fonts, logos and b7- classes are copied from.
DESIGN_VERSION  ?= $(shell tr -d '[:space:]' < DESIGN_VERSION)
VENV            ?= .venv
PY              := $(VENV)/bin/python
MKDOCS          := $(VENV)/bin/mkdocs
GOPATH          ?= $(shell go env GOPATH 2>/dev/null || echo $$HOME/go)
export PATH     := $(GOPATH)/bin:$(PATH)
PORT            ?= 8000

help:
	@echo "beskar7 website"
	@echo ""
	@echo "  install        Create $(VENV) and install the pinned MkDocs toolchain"
	@echo "  sync-design    Copy tokens, fonts, logos and b7- classes from beskar7/design at DESIGN_VERSION"
	@echo "  generate-crds  Regenerate src/docs/reference/crd-reference.md from beskar7 at BESKAR7_VERSION"
	@echo "  build          Build the site into site/"
	@echo "  build-strict   Build and fail on any warning (what CI runs)"
	@echo "  serve          Serve with live reload on http://127.0.0.1:$(PORT)"
	@echo "  check          build-strict plus the internal link and asset checks"
	@echo "  clean          Remove site/, the venv and the generator checkouts"

$(MKDOCS): requirements.txt
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install --quiet --upgrade pip
	$(VENV)/bin/pip install --quiet -r requirements.txt
	@touch $(MKDOCS)

install: $(MKDOCS)

clone-beskar7:
	@if [ -d "$(BESKAR7_DIR)/.git" ]; then \
		git -C $(BESKAR7_DIR) fetch --quiet --tags --force origin && git -C $(BESKAR7_DIR) checkout --quiet --detach $(BESKAR7_VERSION); \
	else \
		git clone --quiet $(BESKAR7_REPO) $(BESKAR7_DIR) && git -C $(BESKAR7_DIR) checkout --quiet --detach $(BESKAR7_VERSION); \
	fi
	@echo "beskar7 at $(BESKAR7_VERSION)"

clone-design:
	@if [ -d "$(DESIGN_DIR)/.git" ]; then \
		git -C $(DESIGN_DIR) fetch --quiet origin && git -C $(DESIGN_DIR) checkout --quiet --detach $(DESIGN_VERSION); \
	else \
		git clone --quiet $(DESIGN_REPO) $(DESIGN_DIR) && git -C $(DESIGN_DIR) checkout --quiet --detach $(DESIGN_VERSION); \
	fi
	@echo "design at $(DESIGN_VERSION)"

sync-design: clone-design
	python3 tools/sync-design.py $(DESIGN_DIR)

generate-crds: clone-beskar7
	@command -v crd-ref-docs >/dev/null || go install github.com/elastic/crd-ref-docs@$(CRD_REF_DOCS_VERSION)
	tools/gen-crd-docs.sh $(BESKAR7_DIR)

diagrams: ## Regenerate the token-painted SVG diagrams in diagrams/
	python3 tools/build-diagrams.py

build: install
	$(MKDOCS) build

build-strict: install
	$(MKDOCS) build --strict

serve: install
	$(MKDOCS) serve --dev-addr 127.0.0.1:$(PORT) --watch overrides

check: build-strict
	$(PY) tools/check-site.py site

clean:
	rm -rf site/ .cache/ $(VENV) $(BESKAR7_DIR)/ $(DESIGN_DIR)/
