"""
daily_commit.py
---------------
Daily Commit Agent — makes 1-3 commits per day to a random eligible repository,
keeping the authenticated user's GitHub contribution graph active.

Usage:
    python daily_commit.py            # normal run (no-op if already ran today)
    python daily_commit.py --force    # bypass the once-per-day guard
"""

import argparse
import base64
import logging
import random
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from github_client import GitHubClient, GitHubAPIError
from utils import (
    check_kill_switch,
    get_github_token,
    load_config,
    load_state,
    save_state,
    setup_logging,
    PROJECT_ROOT,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Core logic helpers
# ---------------------------------------------------------------------------

def select_repository(repos: list[dict], last_repo: Optional[str]) -> dict:
    """
    Randomly select one repository from *repos*, avoiding *last_repo* where
    possible (falls back to any repo if there is only one eligible option).
    """
    candidates = [r for r in repos if r["name"] != last_repo]
    if not candidates:
        # Only one repo available; must reuse it.
        candidates = repos
    chosen = random.choice(candidates)
    logger.info("Selected repository: %s", chosen["name"])
    return chosen


def build_log_line() -> str:
    """Return a timestamped log line to append to the tracking file."""
    return f"[{datetime.utcnow().isoformat(timespec='seconds')}Z] Automated daily contribution\n"


def make_commits(
    client: GitHubClient,
    username: str,
    repo: dict,
    commit_count: int,
    messages: list[str],
    tracking_file: str,
) -> None:
    """
    Push *commit_count* commits to the tracking file in *repo*.
    Each commit appends one timestamped line so every commit has different content.
    """
    repo_name = repo["name"]
    branch = client.get_default_branch(username, repo_name)
    logger.info(
        "Making %d commit(s) to %s/%s on branch '%s'",
        commit_count,
        username,
        repo_name,
        branch,
    )

    for i in range(commit_count):
        # Fetch current file SHA (None if file doesn't exist yet)
        sha = client.get_file_sha(username, repo_name, tracking_file, branch)

        # Build new content: for update, we can only set the full content via the API,
        # so we append a new line each iteration by fetching the current content first.
        if sha:
            # Retrieve current content
            import requests
            resp = requests.get(
                f"https://api.github.com/repos/{username}/{repo_name}/contents/{tracking_file}",
                headers={
                    "Authorization": f"token {client._session.headers['Authorization'].split()[-1]}",
                    "Accept": "application/vnd.github.v3+json",
                },
                params={"ref": branch},
                timeout=15,
            )
            if resp.ok:
                current_b64 = resp.json().get("content", "").replace("\n", "")
                current_text = base64.b64decode(current_b64).decode("utf-8")
            else:
                current_text = ""
        else:
            current_text = "# GitHub Activity Log\n"

        new_content = current_text + build_log_line()
        encoded = base64.b64encode(new_content.encode("utf-8")).decode("utf-8")

        message = random.choice(messages)
        client.create_or_update_file(
            username=username,
            repo=repo_name,
            path=tracking_file,
            content_b64=encoded,
            message=message,
            branch=branch,
            sha=sha,
        )
        logger.info("  Commit %d/%d pushed: '%s'", i + 1, commit_count, message)


# ---------------------------------------------------------------------------
# Agent entry point
# ---------------------------------------------------------------------------

def run(force: bool = False) -> None:
    cfg = load_config()
    setup_logging(cfg)
    check_kill_switch(cfg, logger)

    logger.info("=== Daily Commit Agent starting ===")

    dc_cfg = cfg["daily_commit"]
    state_file = PROJECT_ROOT / dc_cfg["state_file"]
    state = load_state(state_file)

    today = date.today().isoformat()

    # Idempotency guard
    if not force and state.get("last_run_date") == today:
        logger.info(
            "Agent already ran today (%s). Use --force to bypass. Exiting.", today
        )
        return

    token = get_github_token()
    username = cfg["github"]["username"]
    client = GitHubClient(token)

    # Fetch eligible repositories
    try:
        repos = client.list_user_repos(username)
    except GitHubAPIError as exc:
        logger.error("Failed to list repositories: %s", exc)
        sys.exit(1)

    if not repos:
        logger.warning("No eligible repositories found for user '%s'. Exiting.", username)
        return

    last_repo = state.get("last_targeted_repo")
    repo = select_repository(repos, last_repo)

    commit_count = random.randint(
        dc_cfg["commit_count_min"],
        dc_cfg["commit_count_max"],
    )
    messages = dc_cfg["commit_messages"]
    tracking_file = dc_cfg["tracking_file"]

    try:
        make_commits(client, username, repo, commit_count, messages, tracking_file)
    except GitHubAPIError as exc:
        logger.error("Commit operation failed: %s", exc)
        sys.exit(1)

    # Persist state
    state["last_run_date"] = today
    state["last_targeted_repo"] = repo["name"]
    save_state(state_file, state)
    logger.info(
        "State saved. Last run: %s | Last repo: %s", today, repo["name"]
    )
    logger.info("=== Daily Commit Agent finished successfully ===")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Daily Commit Agent — keeps your GitHub contribution graph active."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass the once-per-day idempotency guard (useful for testing).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    run(force=args.force)
