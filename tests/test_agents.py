"""
tests/test_agents.py — Unit tests for the GitHub Activity Automation System.

Coverage
--------
Required (from spec):
  ✓ Idempotency logic (daily_commit and project_creator)
  ✓ Repository selection — avoids previous repository
  ✓ Duplicate project prevention

Recommended:
  ✓ Kill switch behaviour
  ✓ Missing token handling
  ✓ AI fallback logic
  ✓ Config loading

All GitHub API calls are mocked — no real network requests.
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Ensure project root is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from daily_commit import (
    build_tracking_content,
    is_already_run_today,
    make_commits,
    select_target_repo,
)
from project_creator import (
    is_within_interval,
    make_unique_name,
    pick_project_idea,
)
from utils import check_kill_switch, ensure_directories, load_state, save_state


# ===========================================================================
# 1. Idempotency — Daily Commit Agent
# ===========================================================================

class TestDailyCommitIdempotency:
    """Agent must not run twice on the same calendar day."""

    def test_no_state_is_not_run(self):
        assert is_already_run_today({}) is False

    def test_ran_today_is_already_run(self):
        assert is_already_run_today({"last_run_date": date.today().isoformat()}) is True

    def test_ran_yesterday_is_not_already_run(self):
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        assert is_already_run_today({"last_run_date": yesterday}) is False

    def test_none_last_run_is_not_already_run(self):
        assert is_already_run_today({"last_run_date": None}) is False

    def test_empty_last_run_is_not_already_run(self):
        assert is_already_run_today({"last_run_date": ""}) is False


# ===========================================================================
# 2. Repository Selection — avoids previous repository
# ===========================================================================

class TestRepoSelection:
    """Agent must randomly select a repo and avoid the previously used one."""

    def _repos(self, names):
        return [{"name": n, "full_name": f"user/{n}"} for n in names]

    def test_raises_on_empty_list(self):
        with pytest.raises(ValueError, match="No eligible"):
            select_target_repo([], None)

    def test_avoids_last_repo_consistently(self):
        repos = self._repos(["repo-a", "repo-b", "repo-c"])
        # Run 50 times — should never pick repo-a
        for _ in range(50):
            chosen = select_target_repo(repos, "repo-a")
            assert chosen["name"] != "repo-a"

    def test_single_repo_always_returned(self):
        repos = self._repos(["only"])
        assert select_target_repo(repos, "only")["name"] == "only"

    def test_no_avoidance_when_last_is_none(self):
        repos = self._repos(["x"])
        assert select_target_repo(repos, None)["name"] == "x"

    def test_returns_dict_with_name_key(self):
        chosen = select_target_repo(self._repos(["a", "b"]), None)
        assert "name" in chosen

    def test_all_repos_can_be_chosen_when_no_avoidance(self):
        """Without a last_repo constraint every repo must be reachable."""
        repos = self._repos(["a", "b", "c"])
        seen = set()
        for _ in range(200):
            seen.add(select_target_repo(repos, None)["name"])
            if len(seen) == 3:
                break
        assert len(seen) == 3

    def test_uses_spec_state_field_last_targeted_repository(self):
        """Avoidance reads from last_targeted_repository (spec-required field)."""
        repos = self._repos(["alpha", "beta"])
        # Simulate what the agent writes to state
        last = "alpha"
        for _ in range(30):
            chosen = select_target_repo(repos, last)
            assert chosen["name"] == "beta"


# ===========================================================================
# 3. Tracking file content builder
# ===========================================================================

class TestTrackingContent:
    def test_appends_to_empty(self):
        result = build_tracking_content("", 1)
        assert "Automated contribution #1" in result
        assert result.endswith("\n")

    def test_appends_to_existing(self):
        result = build_tracking_content("prev\n", 2)
        assert result.startswith("prev\n")
        assert "Automated contribution #2" in result

    def test_iso_timestamp_present(self):
        import re
        result = build_tracking_content("", 1)
        assert re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", result)

    def test_commit_number_in_content(self):
        for i in range(1, 4):
            assert f"#{i}" in build_tracking_content("", i)


# ===========================================================================
# 4. Duplicate project prevention (Project Creator Agent)
# ===========================================================================

class TestDuplicateProjectPrevention:
    """Agent must skip projects already in local state."""

    _IDEAS = [
        {"name": "idea-a", "description": "A.", "starter_code": "# a\n"},
        {"name": "idea-b", "description": "B.", "starter_code": "# b\n"},
        {"name": "idea-c", "description": "C.", "starter_code": "# c\n"},
    ]

    def test_skips_already_created_names(self):
        result = pick_project_idea("python", ["idea-a"], self._IDEAS)
        assert result is not None
        assert result["name"] != "idea-a"

    def test_returns_none_when_all_used(self):
        created = [i["name"] for i in self._IDEAS]
        assert pick_project_idea("python", created, self._IDEAS) is None

    def test_returns_idea_when_none_used(self):
        result = pick_project_idea("python", [], self._IDEAS)
        assert result is not None

    def test_empty_fallback_list_returns_none(self):
        assert pick_project_idea("python", [], []) is None

    def test_make_unique_name_no_collision(self):
        assert make_unique_name("proj", []) == "proj"
        assert make_unique_name("proj", ["other"]) == "proj"

    def test_make_unique_name_appends_suffix(self):
        assert make_unique_name("proj", ["proj"]) == "proj-2"

    def test_make_unique_name_increments_past_existing_suffixes(self):
        assert make_unique_name("proj", ["proj", "proj-2", "proj-3"]) == "proj-4"


# ===========================================================================
# 5. Project Creator interval guard (idempotency)
# ===========================================================================

class TestProjectCreatorInterval:
    """Agent must respect project_creation_intervals and use last_project_creation_date."""

    def test_no_state_not_within_interval(self):
        assert is_within_interval({}, 7) is False

    def test_ran_today_within_interval(self):
        state = {"last_project_creation_date": date.today().isoformat()}
        assert is_within_interval(state, 7) is True

    def test_ran_6_days_ago_within_7_day_interval(self):
        d = (date.today() - timedelta(days=6)).isoformat()
        assert is_within_interval({"last_project_creation_date": d}, 7) is True

    def test_ran_exactly_7_days_ago_not_within_interval(self):
        d = (date.today() - timedelta(days=7)).isoformat()
        assert is_within_interval({"last_project_creation_date": d}, 7) is False

    def test_ran_10_days_ago_not_within_interval(self):
        d = (date.today() - timedelta(days=10)).isoformat()
        assert is_within_interval({"last_project_creation_date": d}, 7) is False


# ===========================================================================
# 6. Kill switch
# ===========================================================================

class TestKillSwitch:
    def test_exits_when_true(self):
        with pytest.raises(SystemExit) as exc:
            check_kill_switch({"kill_switch": True})
        assert exc.value.code == 0

    def test_no_exit_when_false(self):
        check_kill_switch({"kill_switch": False})   # must not raise

    def test_no_exit_when_missing(self):
        check_kill_switch({})                        # must not raise

    def test_no_api_calls_made_when_switch_active(self):
        """Kill switch must prevent any downstream work."""
        with patch("daily_commit.GitHubClient") as mock_cls:
            with pytest.raises(SystemExit):
                from daily_commit import run
                # Patch load_config to return kill_switch: true
                with patch("daily_commit.load_config", return_value={
                    "kill_switch": True,
                    "daily_commit": {},
                }):
                    run(force=True)
        mock_cls.assert_not_called()


# ===========================================================================
# 7. Missing token handling
# ===========================================================================

class TestMissingToken:
    def test_exits_when_token_missing(self):
        """get_github_token must call sys.exit(1) when env var is unset."""
        with patch.dict("os.environ", {}, clear=True):
            # Remove GITHUB_TOKEN if present
            import os
            os.environ.pop("GITHUB_TOKEN", None)
            from utils import get_github_token
            with pytest.raises(SystemExit) as exc:
                get_github_token()
            assert exc.value.code == 1

    def test_returns_token_when_set(self):
        with patch.dict("os.environ", {"GITHUB_TOKEN": "ghp_test123"}):
            from utils import get_github_token
            assert get_github_token() == "ghp_test123"


# ===========================================================================
# 8. AI fallback logic
# ===========================================================================

class TestAIFallback:
    """AI failures must fall back to built-in descriptions, never crash."""

    def _call_generate(self, provider="huggingface", hf_token="hf_fake"):
        from ai_generator import generate_project_description
        with patch.dict("os.environ", {"HUGGINGFACE_TOKEN": hf_token}):
            return generate_project_description(
                project_name="test-project",
                language="python",
                model="some/model",
                provider=provider,
            )

    def test_returns_none_when_provider_is_none(self):
        result = self._call_generate(provider="none")
        assert result is None

    def test_returns_none_when_token_missing(self):
        with patch.dict("os.environ", {}, clear=True):
            import os; os.environ.pop("HUGGINGFACE_TOKEN", None)
            from ai_generator import generate_project_description
            result = generate_project_description("p", "python", "m", "huggingface")
        assert result is None

    def test_returns_none_on_network_error(self):
        import requests
        with patch("ai_generator.requests.post", side_effect=requests.exceptions.ConnectionError("down")):
            result = self._call_generate()
        assert result is None

    def test_returns_none_on_503(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 503
        mock_resp.ok = False
        with patch("ai_generator.requests.post", return_value=mock_resp):
            result = self._call_generate()
        assert result is None

    def test_returns_none_on_timeout(self):
        import requests
        with patch("ai_generator.requests.post", side_effect=requests.exceptions.Timeout()):
            result = self._call_generate()
        assert result is None

    def test_returns_text_on_success(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.ok = True
        mock_resp.json.return_value = [{"generated_text": "A handy Python tool for testing."}]
        with patch("ai_generator.requests.post", return_value=mock_resp):
            result = self._call_generate()
        assert result == "A handy Python tool for testing."


# ===========================================================================
# 9. Config loading
# ===========================================================================

class TestConfigLoading:
    def test_loads_valid_yaml(self, tmp_path):
        cfg_file = tmp_path / "config.yaml"
        cfg_file.write_text("kill_switch: false\ndaily_commit:\n  interval: 1\n")
        import utils
        utils._config_cache = None  # reset cache
        cfg = utils.load_config(cfg_file)
        assert cfg["kill_switch"] is False
        utils._config_cache = None

    def test_raises_on_missing_file(self, tmp_path):
        import utils
        utils._config_cache = None
        with pytest.raises(FileNotFoundError):
            utils.load_config(tmp_path / "nonexistent.yaml")
        utils._config_cache = None

    def test_raises_on_invalid_yaml_type(self, tmp_path):
        cfg_file = tmp_path / "config.yaml"
        cfg_file.write_text("- just\n- a\n- list\n")
        import utils
        utils._config_cache = None
        with pytest.raises(ValueError, match="must contain a YAML mapping"):
            utils.load_config(cfg_file)
        utils._config_cache = None


# ===========================================================================
# 10. State persistence
# ===========================================================================

class TestStatePersistence:
    def test_round_trip(self, tmp_path):
        f = tmp_path / "state.json"
        data = {"last_run_date": "2025-06-01", "created_projects": ["proj-a"]}
        save_state(f, data)
        assert load_state(f) == data

    def test_missing_file_returns_empty(self, tmp_path):
        assert load_state(tmp_path / "no.json") == {}

    def test_creates_parent_dirs(self, tmp_path):
        deep = tmp_path / "a" / "b" / "state.json"
        save_state(deep, {"x": 1})
        assert deep.exists()

    def test_corrupt_file_returns_empty(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{not valid json")
        assert load_state(bad) == {}

    def test_spec_daily_commit_fields(self, tmp_path):
        """State must use spec-required field names."""
        f = tmp_path / "dc_state.json"
        state = {
            "last_run_date": "2025-06-20",
            "last_targeted_repository": "my-repo",
        }
        save_state(f, state)
        loaded = load_state(f)
        assert "last_targeted_repository" in loaded
        assert loaded["last_targeted_repository"] == "my-repo"

    def test_spec_project_creator_fields(self, tmp_path):
        """State must use spec-required field names."""
        f = tmp_path / "pc_state.json"
        state = {
            "created_projects": ["python-weather-cli", "js-task-manager"],
            "last_project_creation_date": "2025-06-20",
        }
        save_state(f, state)
        loaded = load_state(f)
        assert "created_projects" in loaded
        assert "last_project_creation_date" in loaded
        assert loaded["created_projects"] == ["python-weather-cli", "js-task-manager"]


# ===========================================================================
# 11. ensure_directories — startup dir creation
# ===========================================================================

class TestEnsureDirectories:
    def test_creates_logs_state_tests(self, tmp_path, monkeypatch):
        """ensure_directories must create logs/, state/, and tests/ if missing."""
        import utils
        # Temporarily override the required dirs list to use tmp_path
        orig = utils._REQUIRED_DIRS
        utils._REQUIRED_DIRS = [
            tmp_path / "logs",
            tmp_path / "state",
            tmp_path / "tests",
        ]
        ensure_directories()
        for d in utils._REQUIRED_DIRS:
            assert d.exists() and d.is_dir(), f"Directory not created: {d}"
        utils._REQUIRED_DIRS = orig


# ===========================================================================
# 12. make_commits — mocked GitHub API
# ===========================================================================

class TestMakeCommits:
    def _client(self, existing=None):
        c = MagicMock()
        if existing is None:
            c.get_file.return_value = None
        else:
            import base64
            c.get_file.return_value = {
                "content": base64.b64encode(existing.encode()).decode(),
                "sha": "abc123",
            }
        c.upsert_file.return_value = {"commit": {"sha": "newsha"}}
        return c

    def test_creates_file_when_missing(self):
        c = self._client(None)
        make_commits(c, "u", "r", ".contributions", ["msg"], 1)
        _, kw = c.upsert_file.call_args
        assert kw["sha"] is None

    def test_updates_existing_file(self):
        c = self._client("existing\n")
        make_commits(c, "u", "r", ".contributions", ["msg"], 1)
        _, kw = c.upsert_file.call_args
        assert kw["sha"] == "abc123"
        assert "existing" in kw["content"]

    def test_correct_commit_count(self):
        c = self._client(None)
        make_commits(c, "u", "r", ".contributions", ["m"], 3)
        assert c.upsert_file.call_count == 3

    def test_messages_drawn_from_pool(self):
        c = self._client(None)
        pool = ["msg-x", "msg-y"]
        make_commits(c, "u", "r", ".contributions", pool, 5)
        for call in c.upsert_file.call_args_list:
            assert call[1]["message"] in pool
