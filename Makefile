SERVICES := karaoke_app spleeter_service basicpitch_service
RUFF := uvx ruff@0.12.9
COMPOSE_E2E := docker compose -f docker-compose.yml -f docker-compose.e2e.yml

.PHONY: help install lint format test test-frontend build up down e2e clip $(addprefix test-,$(SERVICES))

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

test: $(addprefix test-,$(SERVICES)) test-frontend  ## Run every service's tests and the frontend tests

$(addprefix test-,$(SERVICES)): test-%:  ## Run one service's tests, e.g. make test-spleeter_service
	cd $* && uv run pytest

test-frontend:  ## Unit tests of the player (needs Node 22+; or use the container command in the README)
	cd frontend && npm test

e2e:  ## Whole pipeline on the compose stack, CPU only (see tests/e2e/README.md)
	$(COMPOSE_E2E) up -d --build redpanda minio spleeter-service basicpitch-service karaoke-app
	uv run --no-project --with pytest --with kafka-python --with minio --with numpy pytest -m e2e tests/e2e
	$(COMPOSE_E2E) down -v

clip:  ## Write the synthesised test clip and its reference MIDI to /tmp
	uv run --no-project --with numpy --with mido python -m shared.utils.synth_clip /tmp/open-strings.wav --midi /tmp/open-strings.mid

build:  ## Build all images
	docker compose build

up:  ## Start the stack
	docker compose up -d

down:  ## Stop the stack
	docker compose down
