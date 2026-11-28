#!/usr/bin/env python3
"""Fork only public, non-fork repositories created by SOURCE_OWNER after setup."""

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API = "https://api.github.com"
OWNER = os.environ.get("SOURCE_OWNER", "moxuan1121")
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
        body = exc.read().decode("utf-8", errors="replace")
        try:
            details = json.loads(body)
        except json.JSONDecodeError:
            details = {"message": body}
        return exc.code, details
    except URLError as exc:
        raise RuntimeError(f"Network error: {exc}") from exc


def list_source_repositories():
    repos = []
    page = 1
    while True:
        url = (
            f"{API}/users/{OWNER}/repos"
            f"?type=owner&sort=created&direction=desc&per_page=100&page={page}"
        )
        status, result = api_request(url, authenticated=False)
        if status != 200:
            raise RuntimeError(f"Cannot list {OWNER}'s repositories: HTTP {status}: {result}")
        if not result:
            break
        repos.extend(result)
        if len(result) < 100:
            break
        page += 1
    return repos


def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main():
    repos = list_source_repositories()
    eligible = [
        repo for repo in repos
        if repo.get("owner", {}).get("login", "").lower() == OWNER.lower()
        and repo.get("visibility", "public") == "public"
        and not repo.get("private", False)
        and not repo.get("fork", False)
    ]

    if not STATE_PATH.exists():
        state = {
            "source_owner": OWNER,
            "initialized_at": datetime.now(timezone.utc).isoformat(),
            "seen_repo_ids": sorted(str(repo["id"]) for repo in eligible),
            "forked_repo_ids": [],
        }
        save_state(state)
        print(
            f"Baseline initialized: recorded {len(eligible)} existing public "
            f"non-fork repositories from {OWNER}. No repositories were forked."
        )
        return 0

    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if state.get("source_owner", "").lower() != OWNER.lower():
        raise RuntimeError("State file belongs to a different SOURCE_OWNER; refusing to continue.")

    seen = set(str(item) for item in state.get("seen_repo_ids", []))
    forked = set(str(item) for item in state.get("forked_repo_ids", []))
    new_repos = [
        repo for repo in eligible
        if str(repo["id"]) not in seen
        and repo.get("created_at", "") > state.get("initialized_at", "")
    ]
    new_repos.sort(key=lambda item: item.get("created_at", ""))

    if not new_repos:
        print("No newly created public repositories found.")
    else:
        print(f"Found {len(new_repos)} new public non-fork repository/repositories.")

    for repo in new_repos:
        repo_id = str(repo["id"])
        full_name = repo["full_name"]
        endpoint = f"{API}/repos/{repo['owner']['login']}/{repo['name']}/forks"
        status, result = api_request(endpoint, method="POST", payload={})
        if status == 202:
            forked.add(repo_id)
            print(f"Fork request accepted: {full_name} -> {result.get('html_url', 'your account')}")
        elif status == 422:
            # A fork with this repository may already exist, or GitHub may be
            # temporarily rejecting the request. Confirm before marking complete.
            target_status, target = api_request(
                f"{API}/repos/{os.environ.get('GITHUB_ACTOR', '')}/{repo['name']}"
            )
            if target_status == 200 and target.get("fork", False):
                forked.add(repo_id)
                print(f"Already forked; skipping: {full_name}")
            else:
                print(f"Fork rejected (HTTP 422), will retry next run: {full_name}: {result}")
        else:
            print(f"Fork failed (HTTP {status}), will retry next run: {full_name}: {result}")

        # Remember every repository we've inspected so it isn't treated as new
        # forever. Failed fork attempts remain eligible for retry via pending_ids.
        time.sleep(1)

    pending = set(str(item) for item in state.get("pending_ids", []))
    pending.update(
        str(repo["id"]) for repo in new_repos
        if str(repo["id"]) not in forked
    )
    # Retry previously pending repositories that are still public and eligible.
    current_by_id = {str(repo["id"]): repo for repo in eligible}
    for repo_id in sorted(pending - {str(repo["id"]) for repo in new_repos}):
        repo = current_by_id.get(repo_id)
        if not repo or repo_id in forked:
            continue
        endpoint = f"{API}/repos/{repo['owner']['login']}/{repo['name']}/forks"
        status, result = api_request(endpoint, method="POST", payload={})
        if status == 202:
            forked.add(repo_id)
            print(f"Retry accepted: {repo['full_name']}")
        elif status == 422:
            target_status, target = api_request(
                f"{API}/repos/{os.environ.get('GITHUB_ACTOR', '')}/{repo['name']}"
            )
            if target_status == 200 and target.get("fork", False):
                forked.add(repo_id)
                print(f"Retry found existing fork: {repo['full_name']}")
            else:
                print(f"Retry still rejected for {repo['full_name']}: {result}")
        else:
            print(f"Retry failed for {repo['full_name']} (HTTP {status}): {result}")
        time.sleep(1)

    # Add all currently visible source IDs to the seen set. Pending IDs preserve
    # retry attempts without causing old repositories to be forked at startup.
    seen.update(str(repo["id"]) for repo in eligible)
    state["seen_repo_ids"] = sorted(seen)
    state["forked_repo_ids"] = sorted(forked)
    state["pending_ids"] = sorted(pending - forked)
    state["last_checked_at"] = datetime.now(timezone.utc).isoformat()
    save_state(state)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
