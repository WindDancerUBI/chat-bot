#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

ENVIRONMENT="${ENVIRONMENT:-dev}"
ENV_FILE=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        -e|--env)
            if [[ $# -lt 2 ]]; then
                echo "Usage: $0 [--env <name>] [--env-file <path>]" >&2
                exit 1
            fi
            ENVIRONMENT="$2"
            shift 2
            ;;
        --env-file)
            if [[ $# -lt 2 ]]; then
                echo "Usage: $0 [--env <name>] [--env-file <path>]" >&2
                exit 1
            fi
            ENV_FILE="$2"
            shift 2
            ;;
        *)
            echo "Unknown argument: $1" >&2
            echo "Usage: $0 [--env <name>] [--env-file <path>]" >&2
            exit 1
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
    ENV_FILE="$PROJECT_ROOT/.env.$ENVIRONMENT"
elif [[ "$ENV_FILE" != /* ]]; then
    ENV_FILE="$PROJECT_ROOT/$ENV_FILE"
fi

if [[ ! -f "$ENV_FILE" ]]; then
    echo "Env file not found: $ENV_FILE" >&2
    exit 1
fi

export ENV_FILE

if [ -x "$PROJECT_ROOT/.venv/bin/python" ]; then
    PYTHON_BIN="$PROJECT_ROOT/.venv/bin/python"
else
    PYTHON_BIN="python"
fi

cd "$PROJECT_ROOT"
exec "$PYTHON_BIN" -m app.worker.runner
