# GitHub Auto Fork

Automatically fork **new public, non-fork repositories** created by [moxuan1121](https://github.com/moxuan1121) into [xiaofeifei996](https://github.com/xiaofeifei996).

## What it does

- Checks every 15 minutes. GitHub scheduled workflows are best-effort and may be delayed.
- The first run records a baseline and deliberately does **not** fork existing repositories.
- Later runs fork repositories created after that baseline.
- Ignores private repositories and repositories that are themselves forks.
- Retries failed fork requests on later runs.
- Supports manual runs from the Actions tab.

## Required one-time setup

Create a fine-grained personal access token while signed in as **xiaofeifei996**:

1. Open https://github.com/settings/personal-access-tokens/new
2. Create a token named `github-auto-fork`.
3. Set the resource owner to `xiaofeifei996`.
4. Under repository permissions, grant:
   - **Contents: Read-only**
   - **Repository creation: Read and write**
5. Generate and copy the token. Never share it or put it in source code.
6. Open this repository's **Settings → Secrets and variables → Actions → New repository secret**.
7. Set the secret name to `FORK_TOKEN`, then paste the token as its value.

These are the permission sets documented for GitHub's create-fork API: https://docs.github.com/en/rest/repos/forks#create-a-fork

## Initialize

After adding `FORK_TOKEN`, open **Actions → Auto Fork New Repositories → Run workflow**.

The first run only creates `data/state.json` with the baseline. It will not fork any existing repositories. The scheduled runs then monitor future public repositories.

## Configuration

- Source account: `moxuan1121`
- Destination account: `xiaofeifei996`
- Source scope: public, non-fork repositories only
