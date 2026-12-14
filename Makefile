# VALORANT Shorts Studio — dev commands. Run `make help`.
SHELL := /bin/bash
UV := uv --directory backend
FIXTURES := backend/tests/fixtures

.PHONY: help setup dev test lint fixtures gen-types check-types render-sample check-tools e2e

help:  ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-15s %s\n", $$1, $$2}'

check-tools:  ## verify ffmpeg/ffprobe/uv/pnpm are installed
	@for t in ffmpeg ffprobe uv pnpm; do command -v $$t >/dev/null || { echo "missing: $$t"; exit 1; }; done; echo "tools ok"

setup:  ## install python (incl. OCR + AI extras) + js deps
	$(UV) sync --all-extras
	pnpm install

dev:  ## run API, worker and web together (Ctrl-C stops all)
	@bash scripts/dev.sh

test:  ## backend tests (generates fixtures first if ffmpeg exists) + TS tests (composition, web)
	@if command -v ffmpeg >/dev/null; then $(MAKE) --no-print-directory fixtures; fi
	$(UV) run pytest -q
	pnpm --dir packages/composition --silent test
	pnpm --dir web --silent test

lint:  ## ruff + TS typecheck
	$(UV) run ruff check studio tests
	pnpm -r --silent typecheck

fixtures:  ## generate tiny test clips into backend/tests/fixtures
	@bash scripts/make_fixtures.sh $(FIXTURES)

gen-types:  ## pydantic -> JSON Schema -> TS types
	@bash scripts/gen_types.sh

check-types:  ## fail if generated TS types are stale
	@bash scripts/gen_types.sh --check

render-sample:  ## headless render of the M1 sample project
	$(UV) run studio render tests/fixtures/project_m1.json -o ../storage/renders/sample.mp4

e2e:  ## whole M1 pipeline on a generated speech clip -> storage/e2e/short.mp4
	$(UV) run python -m studio.devtools.e2e
