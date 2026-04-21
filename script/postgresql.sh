#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENVIRONMENT="${ENVIRONMENT:-dev}"
ENV_FILE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --env)
      if [[ $# -lt 2 ]]; then
        echo "Usage: $0 [--env <dev|prod>] [--env-file <file>] [alembic args...]" >&2
        exit 1
      fi
      ENVIRONMENT="$2"
      shift 2
      ;;
    --env-file|-e)
      if [[ $# -lt 2 ]]; then
        echo "Usage: $0 [--env <dev|prod>] [--env-file <file>] [alembic args...]" >&2
        exit 1
      fi
      ENV_FILE="$2"
      shift 2
      ;;
    *)
      break
      ;;
  esac
done

case "$ENVIRONMENT" in
  dev|prod)
    ;;
  *)
    echo "Invalid environment: $ENVIRONMENT" >&2
    echo "Allowed values: dev, prod" >&2
    exit 1
    ;;
esac

if [[ -z "$ENV_FILE" ]]; then
  ENV_FILE=".env.$ENVIRONMENT"
fi

if [[ "$ENV_FILE" = /* ]]; then
  ENV_PATH="$ENV_FILE"
else
  ENV_PATH="$PROJECT_ROOT/$ENV_FILE"
fi

if [[ ! -f "$ENV_PATH" ]]; then
  echo "Env file not found: $ENV_PATH" >&2
  exit 1
fi

set -a
source "$ENV_PATH"
set +a

export ENV_FILE="$ENV_PATH"

if [[ $# -eq 0 ]]; then
  set -- upgrade head
fi

cd "$PROJECT_ROOT"

if [[ -x "$PROJECT_ROOT/.venv/bin/alembic" ]]; then
  exec "$PROJECT_ROOT/.venv/bin/alembic" -c "$PROJECT_ROOT/alembic.ini" "$@"
elif [[ -x "$PROJECT_ROOT/.venv/bin/python" ]]; then
  exec "$PROJECT_ROOT/.venv/bin/python" -m alembic -c "$PROJECT_ROOT/alembic.ini" "$@"
else
  exec alembic -c "$PROJECT_ROOT/alembic.ini" "$@"
fi
