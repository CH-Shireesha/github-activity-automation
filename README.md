# GitHub Activity Automation System

A configurable Python tool that keeps your GitHub profile active by (1) making daily commits to a randomly selected repository and (2) periodically generating and pushing brand-new stub projects — all driven by a single config file and without touching your code.

---

## Table of Contents

1. [Project Overview](#project-overview)
2. [Prerequisites](#prerequisites)
3. [Setup Instructions](#setup-instructions)
4. [Configuration Guide](#configuration-guide)
5. [API Key Setup](#api-key-setup)
6. [Running the Agents](#running-the-agents)
7. [Scheduling](#scheduling)
8. [Kill Switch](#kill-switch)
9. [Troubleshooting](#troubleshooting)
10. [Project Structure](#project-structure)
11. [Design Decisions & Trade-offs](#design-decisions--trade-offs)

---

## Project Overview

This system contains two automated agents:

- **Daily Commit Agent** (`daily_commit.py`) — selects a random eligible repository each day and pushes 1–3 commits to a tracking file, keeping your contribution graph active.
- **Project Creator Agent** (`project_creator.py`) — periodically creates a new public GitHub repository, seeds it with a README, `.gitignore`, and starter source files, and optionally uses the HuggingFace Inference API to generate a unique project idea.

Both agents are idempotent (safe to run multiple times a day), fully configurable through `config.yaml`, and log all activity to both stdout and a log file.

---

## Prerequisites

| Tool | Minimum Version | Notes |
|---|---|---|
| Python | 3.10 | `python --version` to check |
| Git | 2.x | Only needed for local testing |
| pip | bundled with Python | Used to install dependencies |

No OS-specific dependencies. Works on Linux, macOS, and Windows.

---

## Setup Instructions

### 1. Clone the repository

```bash
git clone https://github.com/<your-username>/github-activity-automation.git
cd github-activity-automation
```

### 2. Create and activate a virtual environment

```bash
# Linux / macOS
python3 -m venv .venv
source .venv/bin/activate

# Windows
python -m venv .venv
.venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Set up environment variables

```bash
cp .env.example .env
# Open .env and fill in your GITHUB_TOKEN (see API Key Setup below)
```

### 5. Update config.yaml

Open `config.yaml` and set `github.username` to your GitHub username. Review all other settings and adjust as needed.

---

## Configuration Guide

All settings live in `config.yaml`. You should never need to edit any `.py` file.

### `github`

| Key | Description | Default |
|---|---|---|
| `username` | Your GitHub username | `"your_github_username"` |

### `daily_commit`

| Key | Description | Default |
|---|---|---|
| `tracking_file` | File committed to each day | `"activity.log"` |
| `commit_count_min` | Minimum commits per run | `1` |
| `commit_count_max` | Maximum commits per run | `3` |
| `commit_messages` | Pool of commit messages to choose from | See config |
| `state_file` | Path where run state is persisted | `"state/daily_commit_state.json"` |

### `project_creator`

| Key | Description | Default |
|---|---|---|
| `simple_project_interval_days` | Days between simple project creations | `3` |
| `complex_project_interval_days` | Days between complex project creations | `7` |
| `languages` | Supported stub languages | `["python", "javascript"]` |
| `created_projects_file` | Tracks already-created project names | `"state/created_projects.json"` |
| `state_file` | Path where run state is persisted | `"state/project_creator_state.json"` |
| `fallback_ideas` | Built-in list of project ideas (name, description, language) | See config |

### `kill_switch`

| Key | Description | Default |
|---|---|---|
| `kill_switch` | Set to `true` to halt both agents immediately | `false` |

### `logging`

| Key | Description | Default |
|---|---|---|
| `log_file` | Path to the log file | `"logs/automation.log"` |
| `level` | Log level: `DEBUG`, `INFO`, `WARNING`, `ERROR` | `"INFO"` |

---

## API Key Setup

### GitHub Personal Access Token (required)

1. Go to **GitHub → Settings → Developer settings → Personal access tokens → Tokens (classic)**.
2. Click **Generate new token (classic)**.
3. Give it a descriptive name (e.g. `github-automation`).
4. Select the **`repo`** scope (full repository read/write access). No other scope is needed.
5. Click **Generate token** and copy the token immediately (you won't see it again).
6. Paste it into your `.env` file:

```
GITHUB_TOKEN=ghp_your_token_here
```

### HuggingFace Token (optional)

If you want AI-generated project ideas:

1. Create a free account at https://huggingface.co
2. Go to **Settings → Access Tokens → New token** (read scope is sufficient).
3. Add to `.env`:

```
HUGGINGFACE_TOKEN=hf_your_token_here
```

If this token is absent or the API is unavailable, the agent falls back to the built-in idea list automatically.

---

## Running the Agents

### Daily Commit Agent

```bash
# Normal run (exits immediately if already ran today)
python daily_commit.py

# Force a run regardless of the date guard (useful for testing)
python daily_commit.py --force
```

### Project Creator Agent

```bash
# Normal run (respects the interval configured in config.yaml)
python project_creator.py

# Force a run regardless of the interval
python project_creator.py --force
```

---

## Scheduling

### Linux / macOS — cron

Open your crontab:

```bash
crontab -e
```

Add these lines (adjust paths to your virtual environment and project):

```cron
# Daily Commit Agent — runs every day at 09:00
0 9 * * * /path/to/.venv/bin/python /path/to/github-activity-automation/daily_commit.py >> /path/to/github-activity-automation/logs/cron.log 2>&1

# Project Creator Agent — runs every day at 10:00 (interval logic is handled internally)
0 10 * * * /path/to/.venv/bin/python /path/to/github-activity-automation/project_creator.py >> /path/to/github-activity-automation/logs/cron.log 2>&1
```

### Windows — Task Scheduler

1. Open **Task Scheduler** → **Create Basic Task**.
2. Set the trigger to **Daily** at your preferred time.
3. Action: **Start a program**.
   - Program: `C:\path\to\.venv\Scripts\python.exe`
   - Arguments: `C:\path\to\github-activity-automation\daily_commit.py`
4. Repeat for `project_creator.py`.

### GitHub Actions (alternative)

Create `.github/workflows/automate.yml` in any repository:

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
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      - run: pip install -r requirements.txt
      - run: python daily_commit.py
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

---

## Kill Switch

To immediately stop both agents without making any API calls:

1. Open `config.yaml`.
2. Set `kill_switch: true`.
3. Save the file.

On the next scheduled (or manual) run, both agents will log a warning and exit with code 0 before making any API calls. To re-enable, set `kill_switch: false`.

---

## Troubleshooting

### 1. `EnvironmentError: GITHUB_TOKEN is not set`

**Cause:** The `.env` file is missing or the token key is misspelled.

**Fix:**
- Ensure `.env` exists in the project root (copied from `.env.example`).
- Confirm the line reads `GITHUB_TOKEN=ghp_...` with no extra spaces.
- Verify the virtual environment is active when running the scripts.

---

### 2. `GitHub API error 401: Bad credentials`

**Cause:** The token is invalid, expired, or has been revoked.

**Fix:**
- Go to GitHub → Settings → Developer settings → Personal access tokens.
- Regenerate the token and update `.env`.
- Ensure the token has the `repo` scope.

---

### 3. `GitHub API error 422: Repository creation failed`

**Cause:** A repository with the chosen name already exists under your account.

**Fix:**
- The agent checks `repo_exists()` before creating; this error should not occur in normal operation.
- If it does, either delete the conflicting repository on GitHub or add the name to `created_projects.json` manually so the agent skips it in future.

---

### 4. Agent runs every day but no commits appear

**Cause:** The idempotency guard is working as intended — the agent already ran today.

**Fix:** Check `state/daily_commit_state.json` for `last_run_date`. If it matches today, use `--force` to run again or wait until tomorrow.

---

### 5. HuggingFace API returns errors

**Cause:** The model may be loading (cold start) or the free-tier quota is exceeded.

**Fix:** This is handled automatically. The agent logs a warning and falls back to the built-in idea list. No action needed.

---

## Project Structure

```
github-activity-automation/
│
├── daily_commit.py          # Daily Commit Agent — entry point
├── project_creator.py       # Project Creator Agent — entry point
├── github_client.py         # GitHub REST API v3 wrapper
├── utils.py                 # Shared utilities: config, logging, state I/O
│
├── config.yaml              # All configurable parameters (edit this)
├── requirements.txt         # Pinned Python dependencies
├── .gitignore               # Excludes .env, logs/, state/, venv/
├── .env.example             # Template for .env — copy and fill in your tokens
│
├── state/                   # Auto-created at runtime; holds run state (git-ignored)
│   ├── daily_commit_state.json
│   ├── project_creator_state.json
│   └── created_projects.json
│
├── logs/                    # Auto-created at runtime; holds log files (git-ignored)
│   └── automation.log
│
└── tests/
    └── test_agents.py       # Unit tests for idempotency and core logic
```

---

## Design Decisions & Trade-offs

### Why raw `requests` instead of PyGithub?

`requests` keeps the dependency surface minimal and makes the HTTP layer explicit and easy to mock in tests. PyGithub is a larger abstraction that would hide rate-limit details and make the pagination logic less transparent.

### Why JSON files for state persistence?

State is small (a few keys per agent) and only written on a successful run. JSON files are human-readable, require no database setup, and are trivially inspectable for debugging. SQLite would add complexity without benefit at this scale.

### Why YAML for config?

YAML supports comments (unlike JSON), making it easier to document each key inline. The file is loaded read-only at startup, so the PyYAML parse overhead is negligible.

### Trade-off: Contents API vs. Git Data API

The Contents API (used here) is simpler but requires base64-encoding the full file on every update. The Git Data API (blobs + trees + commits) is more efficient for large files or bulk operations. For a small tracking log this is not a concern.

### HuggingFace integration

The external API call is fully optional and degrades gracefully to the fallback list. This keeps the system functional with zero external dependencies beyond GitHub itself.
