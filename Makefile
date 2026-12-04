# Petrichor - task runner. `make help` lists every target.
# The protocol drivers are the pinned `saucisson-gabarit` package (ADR-0018):
# every protocol target below is thin sugar over one `gabarit` subcommand,
# and no copy of the drivers lives in this repository.
# The day cycle target (day-start) implements docs/protocol.md.

UV := uv
GABARIT := $(UV) run gabarit
DAY_TAG := daily-$(shell date +%F)

.DEFAULT_GOAL := help
.PHONY: help install lint format typecheck imports test check web-check english-only \
        adr-sequence audit-cards labels day-start review merge-pr sync-main \
        verify-protection probe-merge night day clean

help: ## List available targets with their description.
	@grep --extended-regexp '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  %-18s %s\n", $$1, $$2}'

install: ## Install the environment and the pre-commit hooks.
	$(UV) sync --locked
	$(UV) run pre-commit install --hook-type pre-commit --hook-type commit-msg \
		--hook-type pre-push

english-only: ## Fail on French artifacts over the repository (ADR-0008 G4/N4).
	$(GABARIT) english-only

adr-sequence: ## Fail on a broken ADR series: duplicates, gaps, misnamed files (ADR-0017 gate).
	$(GABARIT) adr-sequence

audit-cards: ## List the card-less changes on daily since the morning restore point (ADR-0005).
	$(GABARIT) audit-cards

labels: ## Create the protocol labels on GitHub when missing (gh).
	$(GABARIT) labels

lint: ## Lint the product tree (Ruff, ADR-0002/0004).
	$(UV) run ruff check .

format: ## Format every file in place (Ruff).
	$(UV) run ruff format .

typecheck: ## Run the strict type checker over the product tree (mypy, ADR-0003).
	$(UV) run mypy src tests

imports: ## Verify the onion layer contract (import-linter, ADR-0002).
	$(UV) run lint-imports

test: ## Run the test suite with branch coverage (ADR-0004).
	$(UV) run pytest

web-check: ## Web front gates: locked install, strict typecheck, i18n completeness, unit tests, build.
	cd web && npm ci --no-audit --no-fund
	cd web && npm run typecheck
	cd web && npm run i18n:check
	cd web && npm test
	cd web && npm run build

check: english-only adr-sequence lint gate-format typecheck imports test ## Full quality gate: run before reporting work.

gate-format: ## Fail if any file is not ruff-formatted (CI front).
	$(UV) run ruff format --check .

day-start: ## Tag the morning restore point on `daily` (docs/protocol.md).
	git tag "$(DAY_TAG)"

review: ## Run the per-commit review of pull request PR=N (ADR-0006).
	$(GABARIT) review --pr-number $(PR)

merge-pr: ## Merge pull request PR=N into daily after review and CI (ADR-0005).
	$(GABARIT) merge-pr --pr-number $(PR)

sync-main: ## Prove the daily-to-main range, post the record; MERGE=1 only on human order (ADR-0016).
	$(GABARIT) sync-main --pr-number $(PR) $(if $(MERGE),--merge)

verify-protection: ## Verify the GitHub merge settings and branch protections (ADR-0016).
	$(GABARIT) protection

probe-merge: ## Replay this branch onto BASE=origin/daily, probe each commit (ADR-0008 N5/H5).
	$(GABARIT) probe-merge --base-ref "$(BASE)"

night: ## Run the unattended loop: ISSUES="12,13,14", MILESTONES="3,4", or auto-discovery when empty (ADR-0007).
	$(GABARIT) night --issues "$(ISSUES)" --milestones "$(MILESTONES)"

day: ## Run the attended day loop: poll the day-control issue, one session per reference (ADR-0015).
	$(GABARIT) day

clean: ## Remove caches and build outputs.
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov \
		build dist .review .night .day node_modules
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
