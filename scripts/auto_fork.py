#!/usr/bin/env python3
"""Fork only public, non-fork repositories created after the first-run baseline."""

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API = "https://api.github.com"
SOURCE_OWNER = os.environ.get("SOURCE_OWNER", "moxuan1121")
TARGET_OWNER = os.environ.get("TARGET_OWNER", "xiaofeifei996")
TOKEN = os.environ.get("FORK_TOKEN", "").strip()
STATE_PATH = Path("data/state.json")
HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "github-auto-fork-actions",
}


def api_request(url, method="GET", payload=None, authenticated=True):
    headers = dict(HEADERS)
    if authenticated:
        if not TOKEN:
            raise RuntimeError(
                "FORK_TOKEN is missing. Add it under Settings > Secrets and variables > Actions."
            )
        headers["Authorization"] = f"Bearer {TOKEN}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    request = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw) if raw else {}
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            details = json.loads(raw)
        except json.JSONDecodeError:
            details = {"message": raw}
        return exc.code, details
    except URLError as exc:
        raise RuntimeError(f"GitHub API network error: {exc}") from exc


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def list_source_repositories():
    repos = []
    page = 1
    while True:
        url = (
            f"{API}/users/{SOURCE_OWNER}/repos"
            f"?type=owner&sort=created&direction=desc&per_page=100&page={page}"
        )
        status, result = api_request(url, authenticated=False)
        if status != 200:
            raise RuntimeError(
                f"Cannot list {SOURCE_OWNER}'s repositories: HTTP {status}: {result}"
            )
        if not result:
            break
        repos.extend(result)
        if len(result) < 100:
            break
        page += 1
    return [
        repo for repo in repos
        if repo.get("owner", {}).get("login", "").lower() == SOURCE_OWNER.lower()
        and repo.get("visibility", "public") == "public"
        and not repo.get("private", False)
        and not repo.get("fork", False)
    ]


def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def get_target_login():
    status, user = api_request(f"{API}/user")
    if status != 200:
        raise RuntimeError(f"Cannot identify token owner: HTTP {status}: {user}")
    actual = user.get("login", "")
    if actual.lower() != TARGET_OWNER.lower():
        raise RuntimeError(
            f"FORK_TOKEN belongs to @{actual}, but TARGET_OWNER is @{TARGET_OWNER}. "
            "Refusing to fork into the wrong account."
        )
    return actual


def fork_one(repo, target_login):
    full_name = repo["full_name"]
    endpoint = f"{API}/repos/{repo['owner']['login']}/{repo['name']}/forks"
    status, result = api_request(endpoint, method="POST", payload={})
    if status == 202:
        print(f"Fork request accepted: {full_name}")
        return True

    if status == 422:
        # GitHub may return 422 when the fork already exists. Confirm it rather
        # than silently treating every validation error as success.
        check_status, target_repo = api_request(
            f"{API}/repos/{target_login}/{repo['name']}"
        )
        if check_status == 200 and target_repo.get("fork", False):
            print(f"Already forked; skipping: {full_name}")
            return True

    print(f"Fork not completed for {full_name} (HTTP {status}): {result}")
    return False


def main():
    # Capture the baseline time before listing. A repository created while the
    # initial snapshot is being read will therefore still qualify as new.
    baseline_time = datetime.now(timezone.utc).isoformat()
    repos = list_source_repositories()

    if not STATE_PATH.exists():
        state = {
            "source_owner": SOURCE_OWNER,
            "target_owner": TARGET_OWNER,
            "initialized_at": baseline_time,
            "seen_repo_ids": sorted(str(repo["id"]) for repo in repos),
            "forked_repo_ids": [],
            "pending_ids": [],
        }
        save_state(state)
        print(
            f"Baseline initialized: recorded {len(repos)} existing public, "
            f"non-fork repositories from @{SOURCE_OWNER}. Nothing was forked."
        )
        return 0

    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if state.get("source_owner", "").lower() != SOURCE_OWNER.lower():
        raise RuntimeError("State file belongs to a different SOURCE_OWNER.")
    if state.get("target_owner", TARGET_OWNER).lower() != TARGET_OWNER.lower():
        raise RuntimeError("State file belongs to a different TARGET_OWNER.")

    target_login = get_target_login()
    seen = set(str(value) for value in state.get("seen_repo_ids", []))
    forked = set(str(value) for value in state.get("forked_repo_ids", []))
    pending = set(str(value) for value in state.get("pending_ids", []))
    initialized_at = parse_time(state["initialized_at"])

    current_by_id = {str(repo["id"]): repo for repo in repos}
    new_repos = [
        repo for repo in repos
        if str(repo["id"]) not in seen
        and parse_time(repo["created_at"]) > initialized_at
    ]
    new_repos.sort(key=lambda repo: repo["created_at"])

    # Retry earlier failures as well as newly discovered repositories.
    candidates = {}
    for repo_id in pending:
        if repo_id in current_by_id and repo_id not in forked:
            candidates[repo_id] = current_by_id[repo_id]
    for repo in new_repos:
        repo_id = str(repo["id"])
        if repo_id not in forked:
            candidates[repo_id] = repo

    if not candidates:
        print("No new repositories or pending fork requests.")
    else:
        print(f"Processing {len(candidates)} new/pending repository(s).")

    for repo_id, repo in sorted(
        candidates.items(), key=lambda item: item[1].get("created_at", "")
    ):
        if fork_one(repo, target_login):
            forked.add(repo_id)
            pending.discard(repo_id)
        else:
            pending.add(repo_id)
        time.sleep(1)

    seen.update(str(repo["id"]) for repo in repos)
    state["seen_repo_ids"] = sorted(seen)
    state["forked_repo_ids"] = sorted(forked)
    state["pending_ids"] = sorted(pending)
    state["last_checked_at"] = datetime.now(timezone.utc).isoformat()
    save_state(state)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)
