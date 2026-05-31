"""
tests/test_agents.py
--------------------
Unit tests covering the core business logic of both agents.
Run with: pytest tests/
"""

import base64
import json
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Daily Commit Agent tests
# ---------------------------------------------------------------------------

from daily_commit import select_repository, build_log_line, run as daily_run
from project_creator import should_run_today, pick_project_idea, get_stub_files


# --- Fixtures ---------------------------------------------------------------

SAMPLE_REPOS = [
    {"name": "repo-alpha", "fork": False, "archived": False},
    {"name": "repo-beta", "fork": False, "archived": False},
    {"name": "repo-gamma", "fork": False, "archived": False},
]


# --- select_repository ------------------------------------------------------

class TestSelectRepository:
    def test_avoids_last_repo_when_alternatives_exist(self):
        """Should not select the same repo as last run when others are available."""
        last = "repo-alpha"
        results = {select_repository(SAMPLE_REPOS, last)["name"] for _ in range(50)}
        assert "repo-alpha" not in results

    def test_falls_back_to_single_repo(self):
        """If only one repo exists, it must be selected even if it was last used."""
        single = [{"name": "only-repo", "fork": False, "archived": False}]
        chosen = select_repository(single, "only-repo")
        assert chosen["name"] == "only-repo"

    def test_selects_from_all_when_no_last_repo(self):
        """When last_repo is None, all repos are candidates."""
        names = {select_repository(SAMPLE_REPOS, None)["name"] for _ in range(100)}
        assert len(names) > 1  # randomness touches multiple repos

    def test_selects_correct_type(self):
        """Returned value is a dict with a 'name' key."""
        repo = select_repository(SAMPLE_REPOS, None)
        assert isinstance(repo, dict)
        assert "name" in repo


# --- build_log_line ---------------------------------------------------------

class TestBuildLogLine:
    def test_contains_timestamp(self):
        line = build_log_line()
        assert "Z]" in line

    def test_ends_with_newline(self):
        line = build_log_line()
        assert line.endswith("\n")

    def test_is_string(self):
        assert isinstance(build_log_line(), str)


# --- Idempotency (daily_commit.run) -----------------------------------------

class TestDailyCommitIdempotency:
    def test_no_op_when_already_ran_today(self, tmp_path, monkeypatch):
        """
        When state records today as the last run date and --force is not set,
        the agent must exit without making any API calls.
        """
        # Write state with today's date
        state_file = tmp_path / "state" / "daily_commit_state.json"
        state_file.parent.mkdir(parents=True)
        state_file.write_text(json.dumps({"last_run_date": date.today().isoformat()}))

        cfg = {
            "kill_switch": False,
            "github": {"username": "testuser"},
            "logging": {"level": "ERROR", "log_file": str(tmp_path / "test.log")},
            "daily_commit": {
                "tracking_file": "activity.log",
                "commit_count_min": 1,
                "commit_count_max": 1,
                "commit_messages": ["test"],
                "state_file": str(state_file),
            },
        }

        with (
            patch("daily_commit.load_config", return_value=cfg),
            patch("daily_commit.setup_logging"),
            patch("daily_commit.check_kill_switch"),
            patch("daily_commit.get_github_token", return_value="fake-token"),
            patch("daily_commit.GitHubClient") as mock_client_cls,
            patch("daily_commit.PROJECT_ROOT", tmp_path),
        ):
            mock_client = MagicMock()
            mock_client_cls.return_value = mock_client

            daily_run(force=False)

            # The API client should never be called to list repos
            mock_client.list_user_repos.assert_not_called()

    def test_force_bypasses_guard(self, tmp_path, monkeypatch):
        """
        With --force, even if the agent ran today it should proceed to call
        list_user_repos.
        """
        state_file = tmp_path / "state" / "daily_commit_state.json"
        state_file.parent.mkdir(parents=True)
        state_file.write_text(json.dumps({"last_run_date": date.today().isoformat()}))

        cfg = {
            "kill_switch": False,
            "github": {"username": "testuser"},
            "logging": {"level": "ERROR", "log_file": str(tmp_path / "test.log")},
            "daily_commit": {
                "tracking_file": "activity.log",
                "commit_count_min": 1,
                "commit_count_max": 1,
                "commit_messages": ["chore: test"],
                "state_file": str(state_file),
            },
        }

        fake_repos = [{"name": "my-repo", "fork": False, "archived": False}]

        with (
            patch("daily_commit.load_config", return_value=cfg),
            patch("daily_commit.setup_logging"),
            patch("daily_commit.check_kill_switch"),
            patch("daily_commit.get_github_token", return_value="fake-token"),
            patch("daily_commit.GitHubClient") as mock_client_cls,
            patch("daily_commit.PROJECT_ROOT", tmp_path),
            patch("daily_commit.make_commits"),  # don't actually hit the API
        ):
            mock_client = MagicMock()
            mock_client.list_user_repos.return_value = fake_repos
            mock_client_cls.return_value = mock_client

            daily_run(force=True)

            mock_client.list_user_repos.assert_called_once_with("testuser")


# ---------------------------------------------------------------------------
# Project Creator Agent tests
# ---------------------------------------------------------------------------

class TestShouldRunToday:
    def test_runs_on_first_ever_call(self):
        assert should_run_today({}, interval_days=3, force=False) is True

    def test_does_not_run_before_interval(self):
        from datetime import timedelta
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        state = {"last_run_date": yesterday}
        assert should_run_today(state, interval_days=3, force=False) is False

    def test_runs_when_interval_reached(self):
        from datetime import timedelta
        old_date = (date.today() - timedelta(days=4)).isoformat()
        state = {"last_run_date": old_date}
        assert should_run_today(state, interval_days=3, force=False) is True

    def test_force_always_runs(self):
        state = {"last_run_date": date.today().isoformat()}
        assert should_run_today(state, interval_days=3, force=True) is True


class TestPickProjectIdea:
    SAMPLE_CFG = {
        "project_creator": {
            "fallback_ideas": [
                {"name": "todo-cli", "description": "A CLI TODO app.", "language": "python"},
                {"name": "weather-app", "description": "Weather dashboard.", "language": "python"},
                {"name": "quiz-game", "description": "A quiz game.", "language": "javascript"},
            ]
        }
    }

    def test_returns_idea_not_in_created(self):
        created = ["todo-cli"]
        idea = pick_project_idea(self.SAMPLE_CFG, "python", created)
        assert idea["name"] not in created

    def test_skips_all_created_and_uses_any_language(self):
        created = ["todo-cli", "weather-app"]
        idea = pick_project_idea(self.SAMPLE_CFG, "python", created)
        assert idea["name"] == "quiz-game"

    def test_raises_when_all_exhausted(self):
        created = ["todo-cli", "weather-app", "quiz-game"]
        with pytest.raises(RuntimeError, match="All fallback"):
            pick_project_idea(self.SAMPLE_CFG, "python", created)


class TestGetStubFiles:
    def test_python_stub_has_required_files(self):
        files = get_stub_files("my-project", "A cool project.", "python")
        assert "README.md" in files
        assert ".gitignore" in files
        assert "main.py" in files
        assert "requirements.txt" in files

    def test_javascript_stub_has_required_files(self):
        files = get_stub_files("my-project", "A cool project.", "javascript")
        assert "README.md" in files
        assert ".gitignore" in files
        assert "index.js" in files
        assert "package.json" in files

    def test_readme_contains_project_name(self):
        files = get_stub_files("awesome-tool", "Does something great.", "python")
        assert "awesome-tool" in files["README.md"]

    def test_unsupported_language_raises(self):
        with pytest.raises(ValueError, match="Unsupported language"):
            get_stub_files("proj", "desc", "rust")
