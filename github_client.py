"""
github_client.py — Thin wrapper around the GitHub REST API v3.

Uses the `requests` library with:
  - Automatic retry on transient errors (429, 5xx)
  - Rate-limit awareness (checks X-RateLimit-Remaining header)
  - Structured error logging
"""

from __future__ import annotations

import base64
import time
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from utils import get_logger

logger = get_logger("github_client")

_BASE = "https://api.github.com"
_RATE_LIMIT_BUFFER = 50          # Stop if fewer than this many requests remain
_TIMEOUT = 20                    # seconds per request


def _build_session(token: str) -> requests.Session:
    """Build a requests Session with auth headers and retry logic."""
    session = requests.Session()
    session.headers.update(
        {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github.v3+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
    )
    retry = Retry(
        total=3,
        backoff_factor=1.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    return session


class GitHubClient:
    """Minimal GitHub REST API v3 client."""

    def __init__(self, token: str) -> None:
        self._session = _build_session(token)
        self._token = token

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict | None = None,
        expected_statuses: tuple[int, ...] = (200, 201),
    ) -> requests.Response:
        url = f"{_BASE}{path}"
        try:
            resp = self._session.request(
                method, url, json=json, params=params, timeout=_TIMEOUT
            )
        except requests.exceptions.ConnectionError as exc:
            logger.error("Network error reaching GitHub API: %s", exc)
            raise
        except requests.exceptions.Timeout as exc:
            logger.error("GitHub API request timed out: %s", exc)
            raise

        self._check_rate_limit(resp)

        if resp.status_code not in expected_statuses:
            logger.error(
                "GitHub API %s %s → HTTP %s: %s",
                method,
                path,
                resp.status_code,
                resp.text[:300],
            )
            resp.raise_for_status()

        return resp

    def _check_rate_limit(self, resp: requests.Response) -> None:
        remaining = resp.headers.get("X-RateLimit-Remaining")
        if remaining is None:
            return
        remaining_int = int(remaining)
        if remaining_int < _RATE_LIMIT_BUFFER:
            reset_ts = int(resp.headers.get("X-RateLimit-Reset", time.time() + 60))
            wait_secs = max(0, reset_ts - int(time.time())) + 5
            logger.warning(
                "GitHub rate limit low (%d remaining). Sleeping %ds until reset.",
                remaining_int,
                wait_secs,
            )
            time.sleep(wait_secs)

    # ------------------------------------------------------------------
    # User / repo queries
    # ------------------------------------------------------------------

    def get_authenticated_user(self) -> dict:
        """Return the authenticated user's profile."""
        return self._request("GET", "/user").json()

    def list_user_repos(self) -> list[dict]:
        """
        Return all non-forked, non-archived repos belonging to the
        authenticated user (handles pagination automatically).
        """
        repos: list[dict] = []
        page = 1
        while True:
            data = self._request(
                "GET",
                "/user/repos",
                params={
                    
                    "per_page": 100,
                    "page": page,
                    "affiliation": "owner",
                },
            ).json()
            if not data:
                break
            filtered = [
                r for r in data if not r.get("fork") and not r.get("archived")
            ]
            repos.extend(filtered)
            if len(data) < 100:
                break
            page += 1
        logger.debug("Found %d eligible repos for the authenticated user.", len(repos))
        return repos

    # ------------------------------------------------------------------
    # File / commit operations
    # ------------------------------------------------------------------

    def get_file(self, owner: str, repo: str, path: str) -> dict | None:
        """
        Fetch file metadata + content. Returns None if the file doesn't exist.
        """
        try:
            resp = self._request(
                "GET",
                f"/repos/{owner}/{repo}/contents/{path}",
                expected_statuses=(200,),
            )
            return resp.json()
        except requests.exceptions.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                return None
            raise

    def upsert_file(
        self,
        owner: str,
        repo: str,
        path: str,
        content: str,
        message: str,
        sha: str | None = None,
    ) -> dict:
        """
        Create or update a file in a repo.

        Args:
            owner:   GitHub username / org.
            repo:    Repository name.
            path:    File path within the repo (e.g. ".contributions").
            content: Raw UTF-8 string content.
            message: Commit message.
            sha:     Current blob SHA (required for updates, omit for creates).
        """
        encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
        payload: dict[str, Any] = {"message": message, "content": encoded}
        if sha:
            payload["sha"] = sha

        resp = self._request(
            "PUT",
            f"/repos/{owner}/{repo}/contents/{path}",
            json=payload,
            expected_statuses=(200, 201),
        )
        return resp.json()

    # ------------------------------------------------------------------
    # Repository creation
    # ------------------------------------------------------------------

    def create_repo(
        self,
        name: str,
        description: str = "",
        private: bool = False,
        auto_init: bool = False,
    ) -> dict:
        """Create a new repository and return the API response."""
        payload = {
            "name": name,
            "description": description,
            "private": private,
            "auto_init": auto_init,
        }
        resp = self._request(
            "POST",
            "/user/repos",
            json=payload,
            expected_statuses=(201,),
        )
        logger.info("Created repo: %s", resp.json().get("full_name"))
        return resp.json()

    def repo_exists(self, owner: str, repo: str) -> bool:
        """Return True if the repo already exists."""
        try:
            self._request("GET", f"/repos/{owner}/{repo}", expected_statuses=(200,))
            return True
        except requests.exceptions.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                return False
            raise
