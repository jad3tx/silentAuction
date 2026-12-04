"""Load settings into os.environ before app.config reads them.

- `.env` in the project root (local development), via python-dotenv.
- The server's env file (OPENAUCTION_ENV_FILE, default /etc/openauction/app.env),
  parsed literally: KEY=VALUE per line, everything after the first "=" is the
  value, so passwords can contain any character.
Variables already set in the real environment win.
"""
import os
from pathlib import Path


def parse_literal(path):
    values = {}
    for raw in Path(path).read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value
    return values


def load_env_files():
    try:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    except ImportError:
        pass
    server_env = os.environ.get("OPENAUCTION_ENV_FILE", "/etc/openauction/app.env")
    if os.path.isfile(server_env) and os.access(server_env, os.R_OK):
        for k, v in parse_literal(server_env).items():
            os.environ.setdefault(k, v)
