"""
project_creator.py
------------------
Project Creator Agent — periodically generates new stub projects and pushes them
to the authenticated user's GitHub account.

Usage:
    python project_creator.py            # normal run (respects interval config)
    python project_creator.py --force    # bypass interval guard for testing
"""

import argparse
import base64
import logging
import random
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import requests

from github_client import GitHubClient, GitHubAPIError
from utils import (
    PROJECT_ROOT,
    check_kill_switch,
    get_github_token,
    load_config,
    load_json_list,
    load_state,
    save_json_list,
    save_state,
    setup_logging,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# External AI API integration (HuggingFace Inference API)
# ---------------------------------------------------------------------------

def fetch_ai_project_idea(language: str) -> Optional[dict]:
    """
    Attempt to generate a project idea via the HuggingFace Inference API.
    Returns a dict with 'name' and 'description', or None on failure.
    Falls back gracefully — callers must handle None.
    """
    import os
    from dotenv import load_dotenv

    load_dotenv()
    hf_token = os.getenv("HUGGINGFACE_TOKEN")
    if not hf_token:
        logger.debug("HUGGINGFACE_TOKEN not set; skipping AI idea generation.")
        return None

    prompt = (
        f"Suggest a small open-source {language} project idea for a developer portfolio. "
        "Reply with a JSON object with keys 'name' (slug, no spaces) and 'description' (one sentence). "
        "Only return the JSON object, no extra text."
    )

    try:
        resp = requests.post(
            "https://api-inference.huggingface.co/models/mistralai/Mistral-7B-Instruct-v0.2",
            headers={"Authorization": f"Bearer {hf_token}"},
            json={"inputs": prompt, "parameters": {"max_new_tokens": 80}},
            timeout=20,
        )
        if not resp.ok:
            logger.warning("HuggingFace API returned %d; using fallback.", resp.status_code)
            return None

        import json, re

        raw = resp.json()
        text = raw[0]["generated_text"] if isinstance(raw, list) else str(raw)
        # Extract the first JSON object from the response
        match = re.search(r"\{[^}]+\}", text, re.DOTALL)
        if match:
            idea = json.loads(match.group())
            # Sanitise name to a valid repo slug
            idea["name"] = re.sub(r"[^a-zA-Z0-9\-_]", "-", idea["name"]).lower().strip("-")
            idea["language"] = language
            logger.info("AI-generated project idea: %s", idea["name"])
            return idea

    except Exception as exc:
        logger.warning("AI idea generation failed (%s); using fallback.", exc)

    return None


# ---------------------------------------------------------------------------
# Stub file templates
# ---------------------------------------------------------------------------

PYTHON_MAIN = '''\
"""
{name}
{description}
"""


def main():
    print("Hello from {name}!")


if __name__ == "__main__":
    main()
'''

PYTHON_GITIGNORE = """\
__pycache__/
*.py[cod]
.env
venv/
.venv/
dist/
build/
*.egg-info/
"""

JAVASCRIPT_INDEX = """\
'use strict';

/**
 * {name}
 * {description}
 */

function main() {{
  console.log('Hello from {name}!');
}}

main();
"""

JAVASCRIPT_GITIGNORE = """\
node_modules/
.env
dist/
.DS_Store
*.log
"""

PYTHON_REQUIREMENTS = "# Add your dependencies here\n"
JAVASCRIPT_PACKAGE = """\
{{
  "name": "{name}",
  "version": "1.0.0",
  "description": "{description}",
  "main": "index.js",
  "scripts": {{
    "start": "node index.js"
  }},
  "license": "MIT"
}}
"""


def build_readme(name: str, description: str, language: str) -> str:
    return f"""\
# {name}

> {description}

## Getting Started

### Prerequisites

{"- Python 3.10+" if language == "python" else "- Node.js 18+"}

### Installation

```bash
git clone https://github.com/<your-username>/{name}.git
cd {name}
{"pip install -r requirements.txt" if language == "python" else "npm install"}
```

### Usage

```bash
{"python main.py" if language == "python" else "npm start"}
```

## Contributing

Pull requests are welcome!

## License

MIT
"""


def get_stub_files(name: str, description: str, language: str) -> dict[str, str]:
    """
    Return a mapping of {file_path: file_content} for the chosen language.
    All content is plain text; callers base64-encode before sending to GitHub.
    """
    if language == "python":
        return {
            "README.md": build_readme(name, description, language),
            ".gitignore": PYTHON_GITIGNORE,
            "main.py": PYTHON_MAIN.format(name=name, description=description),
            "requirements.txt": PYTHON_REQUIREMENTS,
        }
    elif language == "javascript":
        return {
            "README.md": build_readme(name, description, language),
            ".gitignore": JAVASCRIPT_GITIGNORE,
            "index.js": JAVASCRIPT_INDEX.format(name=name, description=description),
            "package.json": JAVASCRIPT_PACKAGE.format(name=name, description=description),
        }
    else:
        raise ValueError(f"Unsupported language: {language}")


# ---------------------------------------------------------------------------
# Core agent logic
# ---------------------------------------------------------------------------

def pick_project_idea(cfg: dict, language: str, created: list[str]) -> dict:
    """
    Choose a project idea that has not been created before.
    Tries the AI API first, then falls back to the built-in list.
    Raises RuntimeError if all fallback ideas are exhausted.
    """
    # Try AI-generated idea
    idea = fetch_ai_project_idea(language)
    if idea and idea["name"] not in created:
        return idea

    # Fallback: pick from built-in list filtered by language and not already created
    fallbacks = [
        f for f in cfg["project_creator"]["fallback_ideas"]
        if f["language"] == language and f["name"] not in created
    ]
    if not fallbacks:
        # Relax language filter
        fallbacks = [
            f for f in cfg["project_creator"]["fallback_ideas"]
            if f["name"] not in created
        ]
    if not fallbacks:
        raise RuntimeError("All fallback project ideas have been used. Add more to config.yaml.")

    chosen = random.choice(fallbacks)
    logger.info("Using fallback idea: %s", chosen["name"])
    return chosen


def push_stub_files(
    client: GitHubClient,
    username: str,
    repo_name: str,
    files: dict[str, str],
    branch: str = "main",
) -> None:
    """Push all stub files to the freshly created repository."""
    for file_path, content in files.items():
        encoded = base64.b64encode(content.encode("utf-8")).decode("utf-8")
        client.create_or_update_file(
            username=username,
            repo=repo_name,
            path=file_path,
            content_b64=encoded,
            message=f"chore: add {file_path}",
            branch=branch,
        )
        logger.debug("Pushed %s to %s/%s", file_path, username, repo_name)


def should_run_today(state: dict, interval_days: int, force: bool) -> bool:
    """Return True if enough days have elapsed since the last project creation."""
    if force:
        return True
    last_run = state.get("last_run_date")
    if not last_run:
        return True
    last = date.fromisoformat(last_run)
    return date.today() >= last + timedelta(days=interval_days)


def run(force: bool = False) -> None:
    cfg = load_config()
    setup_logging(cfg)
    check_kill_switch(cfg, logger)

    logger.info("=== Project Creator Agent starting ===")

    pc_cfg = cfg["project_creator"]
    state_file = PROJECT_ROOT / pc_cfg["state_file"]
    created_file = PROJECT_ROOT / pc_cfg["created_projects_file"]

    state = load_state(state_file)
    created_projects: list[str] = load_json_list(created_file)

    # Determine interval (simple vs complex alternates; start with simple)
    run_count = state.get("run_count", 0)
    if run_count % 2 == 0:
        interval_days = pc_cfg["simple_project_interval_days"]
        complexity = "simple"
    else:
        interval_days = pc_cfg["complex_project_interval_days"]
        complexity = "complex"

    if not should_run_today(state, interval_days, force):
        last_run = state.get("last_run_date", "never")
        logger.info(
            "Project creation interval not reached (last run: %s, interval: %d days). "
            "Use --force to bypass.",
            last_run,
            interval_days,
        )
        return

    token = get_github_token()
    username = cfg["github"]["username"]
    client = GitHubClient(token)

    # Pick language
    language = random.choice(pc_cfg["languages"])
    logger.info("Chosen language: %s | Complexity tier: %s", language, complexity)

    # Select project idea
    try:
        idea = pick_project_idea(cfg, language, created_projects)
    except RuntimeError as exc:
        logger.error("Cannot pick project idea: %s", exc)
        sys.exit(1)

    repo_name = idea["name"]
    description = idea["description"]

    # Safety: skip if repo already exists on GitHub
    if client.repo_exists(username, repo_name):
        logger.warning(
            "Repository %s/%s already exists on GitHub; skipping creation.", username, repo_name
        )
    else:
        logger.info("Creating repository: %s/%s", username, repo_name)
        try:
            client.create_repo(repo_name, description, private=False)
        except GitHubAPIError as exc:
            logger.error("Failed to create repository: %s", exc)
            sys.exit(1)

        files = get_stub_files(repo_name, description, language)
        try:
            push_stub_files(client, username, repo_name, files)
        except GitHubAPIError as exc:
            logger.error("Failed to push stub files: %s", exc)
            sys.exit(1)

        logger.info("Repository %s created and seeded successfully.", repo_name)

    # Persist state
    if repo_name not in created_projects:
        created_projects.append(repo_name)
    save_json_list(created_file, created_projects)

    state["last_run_date"] = date.today().isoformat()
    state["last_created_repo"] = repo_name
    state["run_count"] = run_count + 1
    save_state(state_file, state)

    logger.info(
        "State saved. Created project: %s | Total projects created: %d",
        repo_name,
        len(created_projects),
    )
    logger.info("=== Project Creator Agent finished successfully ===")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Project Creator Agent — generates and pushes new stub projects to GitHub."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass the interval guard for testing.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    run(force=args.force)
