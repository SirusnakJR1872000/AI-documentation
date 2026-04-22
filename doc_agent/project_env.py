"""
Load configuration from a single project-root `.env` file.

Using cwd-based paths breaks when uvicorn (or MCP) is started from another directory.
"""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def get_project_root() -> Path:
    return _PROJECT_ROOT


def load_dotenv_once() -> bool:
    """Load only `<project>/.env` (never `.env.example`). Returns True if the file existed."""
    path = _PROJECT_ROOT / ".env"
    if not path.is_file():
        return False
    load_dotenv(dotenv_path=path, override=False)
    return True
