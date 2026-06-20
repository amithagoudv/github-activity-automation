"""
daily_commit.py — Daily Commit Agent for the GitHub Activity Automation System.

Behaviour
---------
1. Reads config from config.yaml and state from state/daily_commit_state.json.
2. Checks kill switch — exits immediately if enabled.
3. Guards against double-runs on the same calendar day (idempotent).
4. Fetches all non-forked, non-archived repos owned by the authenticated user.
5. Selects one at random, avoiding the repo used on the previous run when possible.
6. Makes between N and M commits (configurable) to a tracking file.
7. Persists state (last run date, last repo) for the idempotency guard.

CLI flags
---------
  --force   Bypass the once-per-day guard (useful for testing).
  --config  Path to an alternate config file.
"""

from __future__ import annotations

import argparse
import random
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from github_client import GitHubClient
from utils import (
    check_kill_switch,
    ensure_directories,
    get_github_token,
    get_logger,
    load_config,
    load_state,
    save_state,
)

load_dotenv()

logger = get_logger("daily_commit")


# ---------------------------------------------------------------------------
# Core logic (split into small, testable functions)
# ---------------------------------------------------------------------------


def select_target_repo(repos: list[dict], last_repo_name: str | None) -> dict:
    """
    Select a repo at random from *repos*, avoiding *last_repo_name* when
    more than one repo is available.

    Args:
        repos:          List of repo dicts from the GitHub API.
        last_repo_name: Name of the repo used in the previous run (may be None).

    Returns:
        The chosen repo dict.

    Raises:
        ValueError: If *repos* is empty.
    """
    if not repos:
        raise ValueError("No eligible repositories found for the authenticated user.")

    if len(repos) == 1 or last_repo_name is None:
        chosen = random.choice(repos)
        logger.debug("Selected repo (no avoidance applied): %s", chosen["name"])
        return chosen

    # Try to avoid the previously targeted repo
    candidates = [r for r in repos if r["name"] != last_repo_name]
    if not candidates:
        # Fallback: only one repo available
        candidates = repos

    chosen = random.choice(candidates)
    logger.debug(
        "Selected repo: %s (avoiding previous: %s)", chosen["name"], last_repo_name
    )
    return chosen


def build_tracking_content(existing_content: str, commit_number: int) -> str:
    """Append a timestamped entry to the tracking file content."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    line = f"[{now}] Automated contribution #{commit_number}\n"
    return existing_content + line


def is_already_run_today(state: dict) -> bool:
    """Return True if the agent already ran successfully today."""
    last_run = state.get("last_run_date")
    if not last_run:
        return False
    return last_run == date.today().isoformat()


def make_commits(
    client: GitHubClient,
    owner: str,
    repo_name: str,
    target_file: str,
    commit_messages: list[str],
    commit_count: int,
) -> None:
    """
    Make *commit_count* commits to *target_file* in *repo_name*.

    Each commit appends a new line to the tracking file and uses a
    randomly chosen message from *commit_messages*.
    """
    logger.info(
        "Making %d commit(s) to '%s' in repo '%s'",
        commit_count,
        target_file,
        repo_name,
    )

    for i in range(1, commit_count + 1):
        logger.info("  Commit %d/%d …", i, commit_count)

        # Fetch current state of the file (may not exist yet)
        file_data = client.get_file(owner, repo_name, target_file)
        if file_data:
            import base64
            current_content = base64.b64decode(file_data["content"]).decode("utf-8")
            sha = file_data["sha"]
        else:
            current_content = ""
            sha = None

        new_content = build_tracking_content(current_content, i)
        message = random.choice(commit_messages)

        client.upsert_file(
            owner=owner,
            repo=repo_name,
            path=target_file,
            content=new_content,
            message=message,
            sha=sha,
        )
        logger.info("    ✓ Committed: '%s'", message)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def run(force: bool = False, config_path: Path | None = None) -> None:
    """Main entry point for the Daily Commit Agent."""
    ensure_directories()
    cfg = load_config(config_path)
    check_kill_switch(cfg)

    dc_cfg = cfg["daily_commit"]
    state_file = dc_cfg["state_file"]
    state = load_state(state_file)

    # --- Idempotency guard ---
    if not force and is_already_run_today(state):
        logger.info(
            "Daily Commit Agent already ran today (%s). Use --force to override.",
            state.get("last_run_date"),
        )
        return

    token = get_github_token()
    client = GitHubClient(token)

    # --- Fetch user info ---
    try:
        user = client.get_authenticated_user()
    except Exception as exc:
        logger.error("Failed to fetch authenticated user: %s", exc)
        sys.exit(1)

    owner = user["login"]
    logger.info("Authenticated as: %s", owner)

    # --- Fetch repos ---
    try:
        repos = client.list_user_repos()
    except Exception as exc:
        logger.error("Failed to list repositories: %s", exc)
        sys.exit(1)

    if not repos:
        logger.error(
            "No eligible (non-forked, non-archived) repositories found for '%s'.", owner
        )
        sys.exit(1)

    logger.info("Found %d eligible repo(s).", len(repos))

    # --- Select target repo ---
    # State field: last_targeted_repository (spec-required name)
    last_repo = state.get("last_targeted_repository")
    try:
        target_repo = select_target_repo(repos, last_repo)
    except ValueError as exc:
        logger.error(str(exc))
        sys.exit(1)

    # --- Determine commit count (supports both commit_count_range and min/max keys) ---
    commit_range = dc_cfg.get("commit_count_range", {})
    min_commits = int(commit_range.get("min", dc_cfg.get("commit_count_min", 1)))
    max_commits = int(commit_range.get("max", dc_cfg.get("commit_count_max", 3)))
    commit_count = random.randint(min_commits, max_commits)

    # --- Make commits ---
    target_file = dc_cfg.get("tracking_file_name", dc_cfg.get("target_file", ".contributions"))
    commit_messages: list[str] = dc_cfg.get("commit_message_pool", dc_cfg.get("commit_messages", ["chore: automated commit"]))

    try:
        make_commits(
            client=client,
            owner=owner,
            repo_name=target_repo["name"],
            target_file=target_file,
            commit_messages=commit_messages,
            commit_count=commit_count,
        )
    except Exception as exc:
        logger.error("Failed to make commits: %s", exc, exc_info=True)
        sys.exit(1)

    # --- Persist state (spec-required field names) ---
    state["last_run_date"] = date.today().isoformat()
    state["last_targeted_repository"] = target_repo["name"]
    state["last_run_timestamp"] = datetime.now(timezone.utc).isoformat()
    state["last_commit_count"] = commit_count
    save_state(state_file, state)

    logger.info(
        "Daily Commit Agent completed. %d commit(s) pushed to '%s'.",
        commit_count,
        target_repo["name"],
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Daily Commit Agent — keeps your GitHub contribution graph active.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples
--------
  Run normally (skips if already ran today):
    python daily_commit.py

  Force a run even if already ran today (useful for testing):
    python daily_commit.py --force

  Use a custom config file:
    python daily_commit.py --config /path/to/config.yaml
""",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass the once-per-day idempotency guard.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to an alternate config.yaml file.",
    )
    args = parser.parse_args()
    run(force=args.force, config_path=args.config)


if __name__ == "__main__":
    main()
