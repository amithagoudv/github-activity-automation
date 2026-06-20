"""
utils.py — Shared utilities for the GitHub Activity Automation System.

Provides:
  - Directory auto-creation on startup
  - Config loading and validation
  - Structured logger setup
  - Kill-switch check
  - State persistence helpers
"""

from __future__ import annotations

import json
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import yaml


# ---------------------------------------------------------------------------
# Directory bootstrapping — called at startup by both agents
# ---------------------------------------------------------------------------

_PROJECT_ROOT = Path(__file__).parent
_REQUIRED_DIRS = [
    _PROJECT_ROOT / "logs",
    _PROJECT_ROOT / "state",
    _PROJECT_ROOT / "tests",
]


def ensure_directories() -> None:
    """
    Create all required project directories if they don't already exist.

    This is called once at the start of each agent's ``run()`` so the
    project works correctly on a fresh clone without any manual setup.
    """
    for d in _REQUIRED_DIRS:
        d.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

_CONFIG_PATH = Path(__file__).parent / "config.yaml"
_config_cache: dict | None = None


def load_config(config_path: Path | None = None) -> dict:
    """Load and return the YAML config. Results are cached after first call."""
    global _config_cache
    if _config_cache is not None:
        return _config_cache

    path = config_path or _CONFIG_PATH
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    with path.open("r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)

    if not isinstance(cfg, dict):
        raise ValueError(f"Config file {path} must contain a YAML mapping at the top level.")

    _config_cache = cfg
    return cfg


# ---------------------------------------------------------------------------
# Kill switch
# ---------------------------------------------------------------------------

def check_kill_switch(cfg: dict) -> None:
    """Raise SystemExit if the kill switch is enabled in config."""
    if cfg.get("kill_switch", False):
        get_logger("kill_switch").warning(
            "Kill switch is active — agents halted. "
            "Set kill_switch: false in config.yaml to resume."
        )
        sys.exit(0)


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

_loggers: dict[str, logging.Logger] = {}


def get_logger(name: str, config_path: Path | None = None) -> logging.Logger:
    """Return a named logger configured from config.yaml (cached)."""
    if name in _loggers:
        return _loggers[name]

    try:
        cfg = load_config(config_path)
        log_cfg = cfg.get("logging", {})
        log_file = log_cfg.get("log_file", "logs/automation.log")
        level_name = log_cfg.get("log_level", "INFO").upper()
    except Exception:
        log_file = "logs/automation.log"
        level_name = "INFO"

    level = getattr(logging, level_name, logging.INFO)
    logger = logging.getLogger(name)
    logger.setLevel(level)

    if logger.handlers:
        _loggers[name] = logger
        return logger

    fmt = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler
    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(level)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    # File handler (rotating, 5 MB × 3 backups)
    log_path = Path(log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fh = RotatingFileHandler(log_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    fh.setLevel(level)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    # Prevent propagation to root logger to avoid duplicate output
    logger.propagate = False

    _loggers[name] = logger
    return logger


# ---------------------------------------------------------------------------
# State persistence
# ---------------------------------------------------------------------------

def load_state(state_file: str | Path) -> dict:
    """Load JSON state from *state_file*. Returns empty dict if file missing."""
    path = Path(state_file)
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError) as exc:
        get_logger("state").warning("Could not read state file %s: %s", path, exc)
        return {}


def save_state(state_file: str | Path, state: dict) -> None:
    """Atomically write *state* as JSON to *state_file*."""
    path = Path(state_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2, default=str)
        tmp.replace(path)
    except OSError as exc:
        get_logger("state").error("Failed to save state to %s: %s", path, exc)
        raise


# ---------------------------------------------------------------------------
# GitHub token helper
# ---------------------------------------------------------------------------

def get_github_token() -> str:
    """Read GITHUB_TOKEN from environment. Exits with a clear message if missing."""
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if not token:
        get_logger("auth").error(
            "GITHUB_TOKEN environment variable is not set. "
            "Create a .env file with GITHUB_TOKEN=<your_token> and ensure "
            "python-dotenv is installed, or export the variable in your shell."
        )
        sys.exit(1)
    return token
