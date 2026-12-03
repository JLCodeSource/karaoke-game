SERVICES := karaoke_app separation_service notes_service mcp_service
RUFF := uvx ruff@0.12.9
COMPOSE_E2E := docker compose -f docker-compose.yml -f docker-compose.e2e.yml

.PHONY: help install lint format check test test-changed test-frontend smoke test-services-clean build up down e2e clip \
	$(addprefix test-,$(SERVICES)) $(addprefix unit-,$(SERVICES)) $(addprefix types-,$(SERVICES))

help:  ## List targets
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "%-16s %s\n", $$1, $$2}'

install:  ## Sync every service's virtualenv with uv
	@for s in $(SERVICES); do (cd $$s && uv sync) || exit 1; done

lint:  ## Ruff lint and format check (same version as CI)
	$(RUFF) check .
	$(RUFF) format --check .

format:  ## Apply ruff fixes and formatting
	$(RUFF) check --fix .
	$(RUFF) format .

# Test levels (CI mirrors them, see .github/workflows/ci.yml):
#   make check         while working: lint and the unit tests on fakes (seconds)
#   make test-changed  before pushing: the whole suite, on real servers, of every service the branch changes
#   make e2e           when the pipeline changed: the whole stack, as CI's full level runs it
check: lint types-karaoke_app unit-karaoke_app test-frontend  ## Lint, game server types, the fast unit tests (fakes)

$(addprefix types-,$(SERVICES)): types-%:  ## One service's mypy --strict, e.g. make types-notes_service
	cd $* && uv run mypy .

$(addprefix unit-,$(SERVICES)): unit-%:  ## One service's unit tests only, no servers, e.g. make unit-karaoke_app
	cd $* && uv run pytest -q -m "not integration and not e2e"

test: $(addprefix test-,$(SERVICES)) test-frontend  ## Run every service's tests and the frontend tests

test-changed:  ## Everything the branch's changes need before pushing (vs origin/main)
	scripts/test-changed.sh

test-services-clean:  ## Remove test servers left behind by a killed test run
	docker ps -aq --filter label=karaoke-test | xargs -r docker rm -f -v

$(addprefix test-,$(SERVICES)): test-%:  ## Run one service's tests, e.g. make test-separation_service
	cd $* && uv run pytest

test-frontend:  ## Unit tests of the player (needs Node 24; or use the container command in the README)
	cd frontend && npm ci --silent && npm test

smoke:  ## The player's browser smoke test, in the Playwright container
	docker run --rm -v "$$PWD/frontend":/app -w /app mcr.microsoft.com/playwright:v1.49.1-jammy \
	  bash -c "npm ci --silent && npm run build && npm i --no-save --no-package-lock playwright@1.49.1 >/dev/null 2>&1 && node e2e/smoke.mjs"

e2e:  ## Whole pipeline on the compose stack, CPU only (see tests/e2e/README.md)
	$(COMPOSE_E2E) up -d --build redpanda minio separation-service notes-service karaoke-app
	uv run --no-project --with pytest --with httpx --with kafka-python --with minio --with numpy pytest -m e2e tests/e2e
	$(COMPOSE_E2E) down -v

clip:  ## Write the synthesised test clip and its reference MIDI to /tmp
	uv run --no-project --with numpy --with mido python -m shared.utils.synth_clip /tmp/open-strings.wav --midi /tmp/open-strings.mid

build:  ## Build all images
	docker compose build

up:  ## Start the stack
	docker compose up -d

down:  ## Stop the stack
	docker compose down
