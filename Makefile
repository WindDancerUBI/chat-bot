.PHONY: help run dev \
	db-revision db-up db-down db-history db-current \
	db-revision-dev db-revision-prod db-up-dev db-up-prod db-down-dev db-down-prod

ENV ?= dev
DB_ENV ?= dev
MSG ?= update schema

help:
	@echo "Available commands:"
	@echo "  make run ENV=dev - Start backend server with environment (dev/prod)"
	@echo "  make run-dev         - Alias of make run ENV=dev"
	@echo "  make run-prod         - Alias of make run ENV=prod"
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
	$(MAKE) run ENV=dev

run-prod:
	$(MAKE) run ENV=prod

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