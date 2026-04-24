import os
from pathlib import Path


def _load_env_file(env_file: str = ".env.dev") -> None:
    project_root = Path(__file__).resolve().parents[1]
    env_path = project_root / env_file
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            # Respect explicit env vars from shell/CI and only fill missing keys.
            os.environ.setdefault(key, value)