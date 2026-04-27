.PHONY: help run dev run-dev run-with-worker run-api-dev run-worker run-worker-dev run-worker-prod \
	db-revision db-up db-down db-history db-current \
	db-revision-dev db-revision-prod db-up-dev db-up-prod db-down-dev db-down-prod

ENV ?= dev
DB_ENV ?= dev
MSG ?= update schema

help:
	@echo "Available commands:"
	@echo "  make run ENV=dev - Start backend server with environment (dev/prod)"
	@echo "  make run-dev         - Start API + standalone worker (dev)"
	@echo "  make run-api-dev     - Start API only (dev)"
	@echo "  make run-prod         - Alias of make run ENV=prod"
	@echo "  make run-with-worker ENV=dev - Start API + worker in one terminal"
	@echo "  make run-worker ENV=dev - Start standalone workflow worker"
	@echo "  make run-worker-dev  - Alias of make run-worker ENV=dev"
	@echo "  make run-worker-prod - Alias of make run-worker ENV=prod"
	@echo "  make db-revision MSG=\"create demos table\" [DB_ENV=dev|prod] - Create migration"
	@echo "  make db-up [DB_ENV=dev|prod]       - Alembic upgrade head"
	@echo "  make db-down [DB_ENV=dev|prod]     - Alembic downgrade -1"
	@echo "  make db-history  - Show Alembic history"
	@echo "  make db-current  - Show current Alembic revision"
	@echo "  make db-up-dev / db-up-prod        - Upgrade for fixed environment"
	@echo "  make db-down-dev / db-down-prod    - Downgrade for fixed environment"
	

run:
	./script/run.sh --env "$(ENV)"

run-dev:
	$(MAKE) run-with-worker ENV=dev

run-with-worker:
	bash -c 'bash ./script/run-worker.sh --env "$(ENV)" & worker_pid=$$!; trap "kill $$worker_pid" EXIT INT TERM; ./script/run.sh --env "$(ENV)"'

run-api-dev:
	$(MAKE) run ENV=dev

run-prod:
	$(MAKE) run ENV=prod

run-worker:
	bash ./script/run-worker.sh --env "$(ENV)"

run-worker-dev:
	$(MAKE) run-worker ENV=dev

run-worker-prod:
	$(MAKE) run-worker ENV=prod

db-up:
	./script/postgresql.sh --env "$(DB_ENV)" upgrade head

db-down:
	./script/postgresql.sh --env "$(DB_ENV)" downgrade -1

db-history:
	./script/postgresql.sh --env "$(DB_ENV)" history

db-current:
	./script/postgresql.sh --env "$(DB_ENV)" current

db-revision:
	./script/postgresql.sh revision --autogenerate -m "$(MSG)"

db-up-dev:
	./script/postgresql.sh --env dev upgrade head

db-up-prod:
	./script/postgresql.sh --env prod upgrade head

db-down-dev:
	./script/postgresql.sh --env dev downgrade -1

db-down-prod:
	./script/postgresql.sh --env prod downgrade -1