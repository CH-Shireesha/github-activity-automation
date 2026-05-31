"""
github_client.py
----------------
Thin wrapper around the GitHub REST API v3.
All HTTP calls are centralised here so the agents stay focused on business logic.
"""

import logging
import time
from typing import Any, Optional

import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://api.github.com"
TIMEOUT = 15  # seconds


class GitHubAPIError(Exception):
    """Raised when the GitHub REST API returns a non-2xx response."""

    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        super().__init__(f"GitHub API error {status_code}: {message}")


class GitHubClient:
    """
    Minimal GitHub REST API v3 client.

    All public methods raise GitHubAPIError on non-2xx responses so callers
    can handle failures without inspecting raw HTTP objects.
    """

    def __init__(self, token: str):
        self._session = requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"token {token}",
                "Accept": "application/vnd.github.v3+json",
                "User-Agent": "github-activity-automation/1.0",
            }
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get(self, path: str, params: Optional[dict] = None) -> Any:
        url = f"{BASE_URL}{path}"
        try:
            resp = self._session.get(url, params=params, timeout=TIMEOUT)
        except requests.exceptions.Timeout:
            raise GitHubAPIError(0, f"Request timed out: GET {url}")
        except requests.exceptions.ConnectionError as exc:
            raise GitHubAPIError(0, f"Network error on GET {url}: {exc}")
        self._raise_for_status(resp)
        return resp.json()

    def _post(self, path: str, payload: dict) -> Any:
        url = f"{BASE_URL}{path}"
        try:
            resp = self._session.post(url, json=payload, timeout=TIMEOUT)
        except requests.exceptions.Timeout:
            raise GitHubAPIError(0, f"Request timed out: POST {url}")
        except requests.exceptions.ConnectionError as exc:
            raise GitHubAPIError(0, f"Network error on POST {url}: {exc}")
        self._raise_for_status(resp)
        return resp.json()

    def _put(self, path: str, payload: dict) -> Any:
        url = f"{BASE_URL}{path}"
        try:
            resp = self._session.put(url, json=payload, timeout=TIMEOUT)
        except requests.exceptions.Timeout:
            raise GitHubAPIError(0, f"Request timed out: PUT {url}")
        except requests.exceptions.ConnectionError as exc:
            raise GitHubAPIError(0, f"Network error on PUT {url}: {exc}")
        self._raise_for_status(resp)
        return resp.json()

    @staticmethod
    def _raise_for_status(resp: requests.Response) -> None:
        if not resp.ok:
            try:
                msg = resp.json().get("message", resp.text)
            except Exception:
                msg = resp.text
            raise GitHubAPIError(resp.status_code, msg)

    # ------------------------------------------------------------------
    # Repository queries
    # ------------------------------------------------------------------

    def list_user_repos(self, username: str) -> list[dict]:
        """
        Return all non-forked, non-archived repos for *username*.
        Handles pagination automatically (up to 1 000 repos).
        """
        repos: list[dict] = []
        page = 1
        while True:
            batch = self._get(
                f"/users/{username}/repos",
                params={"type": "owner", "per_page": 100, "page": page},
            )
            if not batch:
                break
            repos.extend(batch)
            if len(batch) < 100:
                break
            page += 1

        filtered = [r for r in repos if not r.get("fork") and not r.get("archived")]
        logger.debug("Found %d eligible repositories for user %s", len(filtered), username)
        return filtered

    def get_default_branch(self, username: str, repo_name: str) -> str:
        """Return the name of the default branch for a repository."""
        data = self._get(f"/repos/{username}/{repo_name}")
        return data.get("default_branch", "main")

    # ------------------------------------------------------------------
    # Commit operations
    # ------------------------------------------------------------------

    def get_file_sha(self, username: str, repo: str, path: str, branch: str) -> Optional[str]:
        """
        Return the current SHA of *path* in *repo*, or None if the file does not exist.
        This SHA is required when updating an existing file via the Contents API.
        """
        try:
            data = self._get(
                f"/repos/{username}/{repo}/contents/{path}",
                params={"ref": branch},
            )
            return data.get("sha")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise

    def create_or_update_file(
        self,
        username: str,
        repo: str,
        path: str,
        content_b64: str,
        message: str,
        branch: str,
        sha: Optional[str] = None,
    ) -> dict:
        """
        Create or update *path* in *repo* via the Contents API.
        *content_b64* must be a base64-encoded string.
        *sha* is required for updates; omit for new files.
        """
        payload: dict[str, Any] = {
            "message": message,
            "content": content_b64,
            "branch": branch,
        }
        if sha:
            payload["sha"] = sha
        return self._put(f"/repos/{username}/{repo}/contents/{path}", payload)

    # ------------------------------------------------------------------
    # Repository creation
    # ------------------------------------------------------------------

    def create_repo(self, name: str, description: str, private: bool = False) -> dict:
        """Create a new repository under the authenticated user's account."""
        payload = {
            "name": name,
            "description": description,
            "private": private,
            "auto_init": False,
        }
        return self._post("/user/repos", payload)

    def repo_exists(self, username: str, repo_name: str) -> bool:
        """Return True if *username*/*repo_name* already exists on GitHub."""
        try:
            self._get(f"/repos/{username}/{repo_name}")
            return True
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return False
            raise
