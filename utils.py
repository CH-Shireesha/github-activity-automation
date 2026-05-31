"""
utils.py
--------
Shared utilities for the GitHub Activity Automation System.
Handles configuration loading, structured logging, and the kill switch.
"""

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).parent
CONFIG_PATH = PROJECT_ROOT / "config.yaml"
STATE_DIR = PROJECT_ROOT / "state"
LOG_DIR = PROJECT_ROOT / "logs"


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def load_config(config_path: Path = CONFIG_PATH) -> dict:
    """Load and return the YAML configuration file as a dict."""
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    with open(config_path, "r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    if cfg is None:
        raise ValueError(f"Config file is empty: {config_path}")
    return cfg


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def setup_logging(cfg: dict) -> logging.Logger:
    """
    Configure and return the root logger.
    Logs are written to both stdout and a rotating log file.
    Log level and file path are driven by config.
    """
    log_cfg = cfg.get("logging", {})
    level_name: str = log_cfg.get("level", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)

    log_file = PROJECT_ROOT / log_cfg.get("log_file", "logs/automation.log")
    log_file.parent.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    # File handler
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    # Avoid adding duplicate handlers on re-import
    if not root_logger.handlers:
        root_logger.addHandler(file_handler)
        root_logger.addHandler(console_handler)

    return root_logger


# ---------------------------------------------------------------------------
# Kill switch
# ---------------------------------------------------------------------------

def check_kill_switch(cfg: dict, logger: logging.Logger) -> None:
    """
    Exit immediately if the kill switch is enabled in config.
    Logs the event before exiting so operators know why the agent stopped.
    """
    if cfg.get("kill_switch", False):
        logger.warning("Kill switch is ACTIVE. Exiting without making any API calls.")
        sys.exit(0)


# ---------------------------------------------------------------------------
# GitHub token
# ---------------------------------------------------------------------------

def get_github_token() -> str:
    """
    Load the GitHub Personal Access Token from the environment.
    Raises EnvironmentError with a helpful message if the token is missing.
    """
    load_dotenv()
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        raise EnvironmentError(
            "GITHUB_TOKEN is not set. "
            "Create a .env file with GITHUB_TOKEN=<your_token> "
            "or export it as an environment variable."
        )
    return token


# ---------------------------------------------------------------------------
# State persistence helpers
# ---------------------------------------------------------------------------

def load_state(state_file: Path) -> dict:
    """Read a JSON state file; return an empty dict if it does not exist."""
    if state_file.exists():
        with open(state_file, "r", encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def save_state(state_file: Path, state: dict) -> None:
    """Atomically write state dict to a JSON file, creating directories if needed."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_file.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)
    tmp.replace(state_file)  # atomic rename


def load_json_list(file_path: Path) -> list:
    """Load a JSON file that contains a list; return [] if missing or invalid."""
    if file_path.exists():
        with open(file_path, "r", encoding="utf-8") as fh:
            try:
                data = json.load(fh)
                return data if isinstance(data, list) else []
            except json.JSONDecodeError:
                return []
    return []


def save_json_list(file_path: Path, data: list) -> None:
    """Write a list to a JSON file, creating parent directories as needed."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = file_path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    tmp.replace(file_path)
