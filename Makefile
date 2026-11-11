SERVICES := karaoke_app spleeter_service basicpitch_service
RUFF := uvx ruff@0.12.9

.PHONY: help install lint format test build up down $(addprefix test-,$(SERVICES))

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

test: $(addprefix test-,$(SERVICES))  ## Run every service's tests

$(addprefix test-,$(SERVICES)): test-%:  ## Run one service's tests, e.g. make test-spleeter_service
	cd $* && uv run pytest

build:  ## Build all images
	docker compose build

up:  ## Start the stack
	docker compose up -d

down:  ## Stop the stack
	docker compose down
