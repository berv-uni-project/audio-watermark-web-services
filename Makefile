# Root task runner for the new backend (backend/). Run from the repository root.
#
#   make up | down | emulator-restart | test | lint | schema | migrate
#   make deploy ENV=dev | make destroy ENV=dev
#
# COMPOSE can be set to `podman compose` or `docker-compose`:  make up COMPOSE="podman compose"
# Compose reads backend/.env when it exists, otherwise backend/.env.example (placeholders only,
# fine for a throwaway local stack). Variables already set in your shell win over both files.
COMPOSE ?= docker compose
PYTHON ?= python
EMULATOR_PORT ?= 9297
ENV ?=

# Emulator_State_Folder: ~/.aws/emulator/<port>. USERPROFILE covers Windows shells.
EMULATOR_STATE_DIR ?= $(or $(HOME),$(USERPROFILE))/.aws/emulator/$(EMULATOR_PORT)
export EMULATOR_STATE_DIR
export EMULATOR_PORT

ENV_FILE := $(if $(wildcard backend/.env),.env,.env.example)
CF := $(COMPOSE) --env-file $(ENV_FILE)
CF_CI := $(CF) -f docker-compose.yml -f docker-compose.ci.yml

.PHONY: up down emulator-restart test lint schema migrate deploy destroy state-dir

# The folder must exist before the stack starts (Requirement 18.8).
state-dir:
	@mkdir -p "$(EMULATOR_STATE_DIR)"

up: state-dir
	cd backend && $(CF) up -d --build --wait api worker

down:
	cd backend && $(CF) down --remove-orphans

# The emulator creates a new CA and credentials on every start, so the dependents are recreated.
emulator-restart: state-dir
	cd backend && $(CF) up -d --force-recreate --no-deps --wait emulator
	cd backend && $(CF) run --rm init
	cd backend && $(CF) up -d --force-recreate --no-deps --wait api worker

# Same compose files as CI (no dev override). Needs the backend virtualenv to be active.
test: state-dir
	cd backend && $(CF_CI) up -d --build --wait postgres redis emulator
	cd backend && $(CF_CI) run --rm init
	cd backend && $(CF_CI) run --rm migrate
	cd backend && $(PYTHON) -m pytest

lint:
	cd backend && $(PYTHON) -m ruff format --check .
	cd backend && $(PYTHON) -m ruff check .
	cd backend && $(PYTHON) -m pylint watermark_core api worker

# Writes docs/openapi.yaml, then regenerates the committed Flutter client in
# mobile/lib/api/generated from it (needs Flutter on PATH). Commit both.
FLUTTER ?= flutter
schema:
	$(PYTHON) scripts/export_openapi.py
	cd mobile && $(FLUTTER) pub get && bash tool/generate_client.sh

migrate: state-dir
	cd backend && $(CF) run --rm migrate

# Terraform deploy and destroy (Requirements 10.3, 10.4). infra/stack is the root module,
# infra/envs/<ENV>/ holds terraform.tfvars and backend.hcl. AWS credentials and the Auth0
# AUTH0_CLIENT_ID / AUTH0_CLIENT_SECRET come from the environment. Set TERRAFORM=tofu to use
# OpenTofu and TF_APPLY_ARGS=-auto-approve for non-interactive runs.
TERRAFORM ?= terraform
TF_STACK := infra/stack
TF_INIT = $(TERRAFORM) -chdir=$(TF_STACK) init -input=false -reconfigure -backend-config=../envs/$(ENV)/backend.hcl
TF_VARS = -var-file=../envs/$(ENV)/terraform.tfvars
# prod keeps its protected resources: destroy removes only the compute (services, scaling, alarms).
TF_PROD_COMPUTE_TARGETS := -target=module.monitoring -target=module.autoscaling -target=module.worker_service -target=module.api_service

.PHONY: tf-check-env infra-test

tf-check-env:
	@case "$(ENV)" in dev|staging|prod) ;; *) echo "ENV must be dev, staging or prod, for example: make deploy ENV=dev" >&2; exit 1;; esac
	@test -f infra/envs/$(ENV)/terraform.tfvars || { echo "infra/envs/$(ENV)/terraform.tfvars not found" >&2; exit 1; }

deploy: tf-check-env
	$(TF_INIT)
	$(TERRAFORM) -chdir=$(TF_STACK) apply -input=false $(TF_VARS) $(TF_APPLY_ARGS)

destroy: tf-check-env
	$(TF_INIT)
	@if [ "$(ENV)" = "prod" ]; then \
	echo "prod: removing compute only, protected resources stay."; \
	$(TERRAFORM) -chdir=$(TF_STACK) destroy -input=false $(TF_VARS) $(TF_PROD_COMPUTE_TARGETS) $(TF_APPLY_ARGS); \
	else \
	$(TERRAFORM) -chdir=$(TF_STACK) destroy -input=false $(TF_VARS) $(TF_APPLY_ARGS); \
	fi

# fmt -check, validate and test for every module, the stack and bootstrap. Needs no AWS credentials.
# Set TERRAFORM=tofu to use OpenTofu.
infra-test:
	$(PYTHON) scripts/infra_test.py --terraform $(TERRAFORM)
