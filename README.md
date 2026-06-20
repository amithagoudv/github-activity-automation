# GitHub Activity Automation System

A configurable, automated tool that interacts with the GitHub REST API to maintain repository activity and auto-generate mini-projects on a schedule. It consists of two autonomous agents: a **Daily Commit Agent** that keeps your contribution graph green, and a **Project Creator Agent** that periodically scaffolds brand-new starter repositories under your account.

---

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [Setup Instructions](#setup-instructions)
3. [API Key Setup](#api-key-setup)
4. [Configuration Guide](#configuration-guide)
5. [Running the Agents](#running-the-agents)
6. [Scheduling](#scheduling)
7. [Kill Switch](#kill-switch)
8. [Running Tests](#running-tests)
9. [Troubleshooting](#troubleshooting)
10. [Project Structure](#project-structure)
11. [Design Decisions](#design-decisions)

---

## Prerequisites

| Tool | Version | Notes |
|------|---------|-------|
| Python | 3.10 or higher | `python --version` to check |
| Git | Any recent version | Only needed to clone this repo |
| GitHub account | — | Required for API access |
| Internet access | — | Required for GitHub API calls |

> **Optional:** A free [HuggingFace](https://huggingface.co) account if you want AI-generated project descriptions.

---

## Setup Instructions

### 1. Clone the repository

```bash
git clone https://github.com/<your-username>/github-activity-automation.git
cd github-activity-automation
```

### 2. Create a virtual environment

```bash
# macOS / Linux
python3 -m venv venv
source venv/bin/activate

# Windows (Command Prompt)
python -m venv venv
venv\Scripts\activate.bat

# Windows (PowerShell)
python -m venv venv
venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Copy the environment template

```bash
cp .env.example .env
```

Then open `.env` and fill in your tokens (see [API Key Setup](#api-key-setup)).

### 5. Verify installation

```bash
python daily_commit.py --help
python project_creator.py --help
```

Both commands should print usage information without errors.

---

## API Key Setup

### GitHub Personal Access Token (required)

1. Go to **GitHub → Settings → Developer settings → Personal access tokens → Tokens (classic)**.
2. Click **Generate new token (classic)**.
3. Give it a descriptive name (e.g. `activity-automation`).
4. Set expiration to your preference (90 days is a safe default).
5. Under **Select scopes**, check **`repo`** (this grants full read/write access to your repositories). Do **not** check `delete_repo` unless you add a cleanup feature.
6. Click **Generate token** and copy the value immediately — you won't see it again.
7. Paste it into your `.env` file:

```dotenv
GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

### HuggingFace Token (optional)

Used only by the Project Creator Agent to generate AI project descriptions. If not set, the agent falls back to built-in descriptions silently.

1. Go to **HuggingFace → Settings → Access Tokens**.
2. Click **New token**, choose **Read** role, and copy the value.
3. Add to `.env`:

```dotenv
HUGGINGFACE_TOKEN=hf_xxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

---

## Configuration Guide

All settings live in **`config.yaml`**. You can change every meaningful parameter here without touching any Python source code.

### Top-level keys

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `kill_switch` | bool | `false` | Set to `true` to immediately halt both agents. See [Kill Switch](#kill-switch). |

---

### `daily_commit` section

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `target_file` | string | `.contributions` | Path of the tracking file within each target repo. Created automatically if it doesn't exist. |
| `commit_count_min` | int | `1` | Minimum number of commits per run. |
| `commit_count_max` | int | `3` | Maximum number of commits per run. Actual count is chosen randomly in `[min, max]`. |
| `commit_messages` | list of strings | *(10 messages)* | Pool of commit messages. One is chosen at random per commit. Add your own here. |
| `state_file` | string | `state/daily_commit_state.json` | Where the agent persists its last-run date and last targeted repo. |

---

### `project_creator` section

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `interval_days` | int | `7` | Minimum number of days between project creation runs. |
| `default_language` | string | `python` | Language used when `--language` flag is not provided. Must match a key under `languages`. |
| `repo_visibility` | string | `public` | `public` or `private`. Controls visibility of created repos. |
| `state_file` | string | `state/project_creator_state.json` | Where the agent persists the list of created projects and last run date. |
| `ai_provider` | string | `huggingface` | External AI provider for description generation. Use `none` to disable. |
| `huggingface_model` | string | `mistralai/Mistral-7B-Instruct-v0.3` | HuggingFace model ID to use for description generation. |
| `fallback_project_ideas.python` | list | *(4 built-in ideas)* | Built-in Python project ideas. Each entry needs `name`, `description`, and `starter_code`. |
| `fallback_project_ideas.javascript` | list | *(2 built-in ideas)* | Built-in JavaScript project ideas. Same structure as Python. |

#### Adding a custom project idea

```yaml
project_creator:
  fallback_project_ideas:
    python:
      - name: "my-custom-tool"
        description: "A custom tool that does something useful."
        starter_code: |
          """My Custom Tool."""
          print("Hello, world!")
```

---

### `languages` section (inside `project_creator`)

| Key | Type | Description |
|-----|------|-------------|
| `extension` | string | File extension for the language (e.g. `.py`). |
| `starter_file` | string | Name of the starter source file to create (e.g. `main.py`). |
| `gitignore_template` | string | Template name (informational; actual content is embedded in code). |

---

### `logging` section

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `log_file` | string | `logs/automation.log` | Path to the rotating log file. Directory is created automatically. |
| `log_level` | string | `INFO` | Log verbosity: `DEBUG`, `INFO`, `WARNING`, or `ERROR`. |

---

## Running the Agents

> **Ensure your virtual environment is activated and `.env` is filled in before running.**

### Daily Commit Agent

```bash
# Normal run (no-op if already ran today)
python daily_commit.py

# Force a run even if already ran today (useful for testing)
python daily_commit.py --force

# Use a custom config file
python daily_commit.py --config /path/to/my_config.yaml
```

### Project Creator Agent

```bash
# Normal run (respects the interval_days setting)
python project_creator.py

# Force a run regardless of interval
python project_creator.py --force

# Create a JavaScript project specifically
python project_creator.py --language javascript

# Combine flags
python project_creator.py --force --language python
```

---

## Scheduling

Choose one method based on your OS.

### Linux / macOS — cron

Open your crontab:

```bash
crontab -e
```

Add these lines (adjust paths to match your installation):

```cron
# Daily Commit Agent — runs every day at 09:00
0 9 * * * cd /path/to/github-activity-automation && /path/to/venv/bin/python daily_commit.py >> logs/cron.log 2>&1

# Project Creator Agent — runs every day at 09:05 (interval check is in code)
5 9 * * * cd /path/to/github-activity-automation && /path/to/venv/bin/python project_creator.py >> logs/cron.log 2>&1
```

To find your Python path: `which python` (inside the activated venv).

### Windows — Task Scheduler

1. Open **Task Scheduler** → **Create Basic Task**.
2. Name it `GitHub Daily Commit Agent`.
3. Set trigger: **Daily** at 09:00.
4. Set action: **Start a program**.
   - Program: `C:\path\to\venv\Scripts\python.exe`
   - Arguments: `daily_commit.py`
   - Start in: `C:\path\to\github-activity-automation`
5. Repeat for the Project Creator Agent.

### GitHub Actions (run from the cloud — no local machine needed)

Create `.github/workflows/automation.yml` in **a separate private repo** (not this one, to avoid committing secrets):

```yaml
name: GitHub Activity Automation

on:
  schedule:
    - cron: '0 9 * * *'   # Daily at 09:00 UTC
  workflow_dispatch:        # Allow manual trigger

jobs:
  daily-commit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          repository: <your-username>/github-activity-automation

      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - run: pip install -r requirements.txt

      - run: python daily_commit.py
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}

  project-creator:
    runs-on: ubuntu-latest
    needs: daily-commit
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      - run: pip install -r requirements.txt
      - run: python project_creator.py
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          HUGGINGFACE_TOKEN: ${{ secrets.HUGGINGFACE_TOKEN }}
```

> **Note:** State files (`state/`) are local. For GitHub Actions, you would need to commit state back to the repo or use an external store (e.g. a Gist) to maintain idempotency across runs.

---

## Kill Switch

To immediately halt **both agents** without any API calls being made:

1. Open `config.yaml`.
2. Change `kill_switch: false` to `kill_switch: true`.
3. Save the file.

The next time either agent is invoked (manually or by cron), it will log a warning and exit with code 0 — making zero API calls.

To resume, set it back to `false`.

---

## Running Tests

```bash
# Run all tests with verbose output
pytest

# Run with coverage report
pytest --cov=. --cov-report=term-missing

# Run a specific test file
pytest tests/test_agents.py

# Run a specific test class
pytest tests/test_agents.py::TestSelectTargetRepo
```

The test suite covers:
- Idempotency logic for both agents
- Repository selection with avoidance logic
- Tracking file content building
- Project idea selection and deduplication
- Unique name generation
- Kill switch behaviour
- State persistence round-trip

---

## Troubleshooting

### 1. `GITHUB_TOKEN environment variable is not set`

**Cause:** The `.env` file is missing, empty, or not in the project root.

**Fix:**
```bash
# Check the file exists
ls -la .env

# Check the token is set correctly (should print your token)
grep GITHUB_TOKEN .env

# Re-copy from template
cp .env.example .env
# Then edit .env and add your token
```

---

### 2. `GitHub API returned HTTP 401`

**Cause:** The token is invalid, expired, or has insufficient scopes.

**Fix:**
1. Go to GitHub → Settings → Developer settings → Personal access tokens.
2. Check that the token hasn't expired.
3. Verify the `repo` scope is checked.
4. If expired, generate a new token and update `.env`.

---

### 3. `GitHub API returned HTTP 422` when creating a repo

**Cause:** A repository with that name already exists on your account.

**Fix:** The Project Creator Agent checks for duplicates in both its local state and on GitHub. If you deleted the state file but kept the repos, re-run with `--force` — the agent will detect the existing repo on GitHub and skip it, then update state.

---

### 4. `No eligible repositories found`

**Cause:** All your repos are forks or archived.

**Fix:** Create at least one non-forked, non-archived repository on GitHub. You can use the Project Creator Agent itself to create the first one:
```bash
python project_creator.py --force
```

---

### 5. `Network error reaching GitHub API`

**Cause:** No internet connection, or GitHub is temporarily down.

**Fix:**
- Check your internet connection.
- Check [githubstatus.com](https://www.githubstatus.com).
- The agents will log the error and exit gracefully — no partial state is written.
- Re-run once connectivity is restored.

---

### 6. Daily Commit Agent says "already ran today" but I want to test

**Fix:** Use the `--force` flag:
```bash
python daily_commit.py --force
```

---

### 7. HuggingFace API returns 503 (model loading)

**Cause:** The model is cold-starting on HuggingFace's free tier.

**Fix:** This is handled automatically — the agent waits and retries once. If it still fails, it falls back to the built-in project description. No action needed.

---

## Project Structure

```
github-activity-automation/
│
├── daily_commit.py          # Daily Commit Agent — entry point
├── project_creator.py       # Project Creator Agent — entry point
├── github_client.py         # GitHub REST API v3 wrapper (auth, repos, files)
├── ai_generator.py          # Optional HuggingFace API integration
├── utils.py                 # Shared utilities: config, logging, state, auth
│
├── config.yaml              # All configurable parameters (no magic numbers in code)
├── requirements.txt         # Pinned Python dependencies
├── pytest.ini               # Pytest configuration
├── .gitignore               # Excludes .env, logs/, state/, venv/
├── .env.example             # Template for the .env file (safe to commit)
│
├── state/                   # Runtime state (auto-created, git-ignored)
│   ├── daily_commit_state.json      # Last run date, last targeted repo
│   └── project_creator_state.json  # Created projects list, last run date
│
├── logs/                    # Log files (auto-created, git-ignored)
│   └── automation.log       # Rotating log — all agent activity with timestamps
│
└── tests/
    ├── __init__.py
    └── test_agents.py       # Unit tests for idempotency, selection, persistence
```

---

## Design Decisions

### State persistence: JSON files over SQLite

JSON files were chosen for simplicity and portability. The state is small (a handful of keys), write operations are infrequent (once per agent run), and JSON is human-readable — making it easy to inspect or reset state manually. SQLite would add complexity with no meaningful benefit at this scale.

### Atomic state writes

State is written to a `.tmp` file first, then renamed into place. This prevents corrupt state if the process is killed mid-write.

### No third-party GitHub library

Raw `requests` calls are used instead of PyGithub. This keeps the dependency footprint minimal, makes the API interaction explicit and easy to audit, and avoids version-compatibility issues.

### Retry logic on 429 / 5xx

The `requests.Session` is configured with `urllib3.util.retry.Retry` to handle transient GitHub API errors automatically, with exponential backoff. Rate-limit headers are checked after every response — if remaining requests drop below a buffer, the agent sleeps until the reset window.

### HuggingFace free tier

The AI description feature uses the HuggingFace Inference API's free tier (no billing required). The integration is fully optional — missing token, 503 model-loading errors, and quota exhaustion all fall back to built-in descriptions without crashing.

### Idempotency via date comparison

The daily commit guard compares today's ISO date string (`YYYY-MM-DD`) against the stored `last_run_date`. This is simple, timezone-safe (using the local date), and survives process restarts since it's persisted to disk.
