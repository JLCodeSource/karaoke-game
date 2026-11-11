SERVICES := 
RUFF := uvx ruff@0.12.9

.PHONY: help lint format

help:  ## List targets
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "%-16s %s\n", $$1, $$2}'

lint:  ## Ruff lint and format check (same version as CI)
	$(RUFF) check .
	$(RUFF) format --check .

format:  ## Apply ruff fixes and formatting
	$(RUFF) check --fix .
	$(RUFF) format .
