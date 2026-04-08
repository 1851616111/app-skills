---
name: sre-app
description: Inspect ArgoCD applications, resolve their GitOps repo/path, and update GitOps config safely with `argocd` and `gh` without syncing or deploying. `sre-app` is the packaged app interface exposed to upstream users.
---

# SRE App

Use this skill for safe ArgoCD and GitOps config work. `sre-app` is the packaged app exposed upstream, but the actual user intent this skill handles is app discovery, repo/path lookup, and scoped config edits.

This skill is intentionally non-deploying:

- inspect ArgoCD applications
- query scoped application logs through `argocd app logs`
- locate the GitHub repo and GitOps path behind an app
- update config files through Git and `gh`
- stop before `argocd app sync`, merge, release, or rollout unless the user explicitly asks

For team onboarding or trial use, treat preflight as mandatory before any app inspection or config change.
This skill should run from a skill-local ArgoCD config file plus a GitHub token provided through environment variables so it works consistently inside the sandbox without asking for passwords in scripts.

Approval policy:

- Treat status checks, app discovery, and repo/path resolution as read-only work.
- Run read-only commands directly without asking the user to type `批准`, `approve`, or any other free-form approval text.
- Only pause for approval or confirmation on commands that can change remote state, write files, or create local repo side effects.
- In text-only chat surfaces such as Feishu/OpenClaw, do not rely on the user replying with `批准` to continue a read-only flow.

Path resolution rule:

- Resolve every `scripts/`, `references/`, and `config/` path relative to the directory that contains this `SKILL.md`.
- Do not assume the current workspace or chat session cwd already points at the skill directory.
- In OpenClaw or other chat agents, prefer executing scripts through a path relative to the OpenClaw root workspace, such as `python skills/<skill-name>/scripts/list_argocd_apps.py`.
- Do not tell the user that `scripts/...` is missing until you have checked the installed skill directory itself.

Shell compatibility rule:

- Do not use Unix-specific shell checks such as `ls -F scripts/` when the runtime shell is PowerShell.
- On Windows/PowerShell, use `Get-ChildItem skills/<skill-name>/scripts` only if directory inspection is truly necessary.
- Prefer running the target script by absolute path instead of probing the directory first.
- If a fallback directory check is needed, use shell-neutral or PowerShell-native syntax and report the exact absolute path that was checked.

## Output Contract

To keep the skill output distinct from the assistant's extra explanation, always render results in two clearly labeled sections:

1. `SRE App Report`
2. `Notes`

Rules:

- Put raw operational findings, command-derived status, resolved app metadata, repo/path info, permission checks, and changed-file summaries in `SRE App Report`.
- Put interpretation, suggested next steps, caveats, and user guidance in `Notes`.
- If a command fails, report the failure reason in `SRE App Report` first, then explain the impact in `Notes`.
- Keep `SRE App Report` concise and factual. Do not mix opinion into it.
- If there is nothing extra to explain, `Notes` may be a single short sentence.
- Default user-facing script output should be Markdown that follows this contract. Keep `--output json` available for machine-readable workflows.
- For preflight, always include `Environment`, `ArgoCD Identity`, `ArgoCD Access`, `GitHub Identity`, `GitHub Repo Access`, and `Execution Readiness`.
- When reporting identity checks, show which skill-local ArgoCD config path and which GitHub token source were used.

## Output Style

Use a compact, structured visual style so users can scan status quickly.

Status markers:

- `✓` for success / ready / available
- `!` for warning / partial readiness / missing higher-level capability
- `✗` for failure / unavailable / blocked

Preferred preflight layout:

```md
**SRE App Report**

### Summary
- ✓ Overall: `PASS`
- ✓ Read-only: `PASS`
- ! Local edit: `WARN`
- ✗ PR ready: `FAIL`

### Environment
- ✓ `python`: `3.13.0`
- ✓ `git`: `2.51.0.windows.1`
- ✓ `argocd`: `v3.3.4`
- ✓ `gh`: `2.88.1`

### ArgoCD Identity
- ✓ Context: `qa-argo.weajp.com`
- ✓ User: `viewer`
- ! Groups: empty

### ArgoCD Access
- ✓ `argocd app list`
- ✓ `argocd app get argocd/weaclaw-frontend`
- ✓ Sync: `Synced`
- ✓ Health: `Healthy`

### GitHub Identity
- ✓ Token source: `GH_TOKEN`
- ✗ `gh auth status`
- ✗ User: unavailable

### GitHub Repo Access
- ! Repo: `owner/repo`
- ✗ PR permission: missing

### Blockers
- ✗ GitHub authentication is not ready for PR operations.

**Notes**

下一步先在运行 skill 的环境里设置 `GH_TOKEN` 或 `GITHUB_TOKEN`，然后重新运行 preflight。
```

Formatting rules:

- Start with a `Summary` block.
- Use one flat list per section; avoid dense paragraphs.
- Keep each line to one fact whenever possible.
- Show blockers and warnings in separate sections when present.
- Prefer direct labels such as `Context`, `User`, `Repo`, `Sync`, and `Health`.

For preflight readiness, always classify results as:

- `PASS`: ready for the checked mode
- `WARN`: partial access is available, but some higher-level operation is not ready
- `FAIL`: the basic prerequisites for that mode are not met

Use these execution modes:

- `read_only_ready`
  - Can inspect app state with ArgoCD
- `local_edit_ready`
  - Can inspect the app and access the backing repo for local config changes
- `pr_ready`
  - Can inspect the app, access the repo, and has enough GitHub permission for PR-oriented workflows

## Workflow

All command examples below are written relative to the OpenClaw root workspace for readability. When actually executing them in OpenClaw or another agent runtime, resolve commands using the OpenClaw root workspace as the current directory.

OpenClaw-safe examples:

```powershell
python skills/sre-app/scripts/check_access.py --app argocd/weaclaw-frontend --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
python skills/sre-app/scripts/list_argocd_apps.py --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
python skills/sre-app/scripts/prepare_gitops_repo.py --app argocd/weaclaw-frontend --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
python skills/sre-app/scripts/query_app_logs.py --app weaclaw-backend --kind Deployment --name weaclaw-backend --tail 100 --since-seconds 1800 --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
Get-ChildItem skills/sre-app/scripts
```

### 1. Run a preflight access check

Run this command first whenever you are about to inspect or edit an app, especially for a first-time user or trial run:

```powershell
python skills/sre-app/scripts/check_access.py --app argocd/weaclaw-frontend --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
```

Default config behavior:

- ArgoCD defaults to the skill-local file `config/argocd/config`
- GitHub access defaults to `GH_TOKEN` or `GITHUB_TOKEN` from the current process, user environment variables, or system environment variables
- Do not rely on copied `hosts.yml`, `%AppData%`, keyring-backed GitHub CLI sessions, or other user-home CLI config locations during normal skill execution
- This avoids sandbox path issues and avoids putting usernames or passwords inside skill scripts
- Treat this preflight command as read-only and run it directly unless the platform itself hard-blocks command execution

Required setup step:

1. copy your ArgoCD config file into `skills/sre-app/config/argocd/config`
2. set `GH_TOKEN` or `GITHUB_TOKEN` in the environment used to run the skill
3. if you just added the variable at the OS level, restart the terminal or Codex session so the new environment is visible
4. rerun preflight from the skill after the local setup is complete

If the skill-local ArgoCD config is missing, or GitHub token is not present in the environment, stop and ask the user to complete setup before continuing.

If you need to point at an external ArgoCD config or context for one run, use:

```powershell
python skills/sre-app/scripts/check_access.py --app argocd/weaclaw-frontend --argocd-config /path/to/external/config --argocd-context qa-argo.weajp.com
```

This preflight should report:

- ArgoCD CLI availability
- Python and Git CLI availability
- ArgoCD current user and groups
- ArgoCD current context
- ArgoCD config path used for this run
- whether skill-local ArgoCD config setup is complete
- whether `argocd app list` works in the current context
- whether `argocd app get <app>` works for the target app
- GitHub CLI availability
- GitHub authenticated user
- GitHub token source used for this run
- whether GitHub token setup is complete
- `gh auth status`
- repo-level GitHub permissions when the repo can be derived from the app, or when `--repo owner/repo` is provided explicitly
- execution readiness grades for `read_only_ready`, `local_edit_ready`, and `pr_ready`
- a final `PASS` / `WARN` / `FAIL` summary with blockers and warnings

If you only want to check GitHub access for a repo without an ArgoCD app, use:

```powershell
python skills/sre-app/scripts/check_access.py --repo owner/repo
```

If the preflight shows missing auth, missing context, or insufficient repo access, stop and fix that before going further.

The preflight script should still return a structured report even when access is incomplete. If skill-local config is missing, use the report to drive setup instead of continuing to app or repo operations.

Credential rule:

- Do not ask the user to place usernames or passwords inside the script arguments.
- Prefer copied skill-local config files prepared by the user as a one-time setup step.
- Use `--argocd-config` and `--argocd-context` only as advanced overrides when local setup is intentionally bypassed.
- If GitHub auth is needed, prefer `GH_TOKEN` or `GITHUB_TOKEN` in the environment instead of copied GitHub CLI config files or keyring-backed `gh` sessions.
- If the ArgoCD config or GitHub token is stale or invalid, stop and ask the user to refresh login and update the local setup.

### 2. Verify the CLIs directly when needed

If you need a minimal manual check, run:

```powershell
argocd version --client
gh --version
```

If `argocd account get-user-info`, `argocd app list`, or `argocd app get` fails with `current-context unset`, first confirm that `skills/sre-app/config/argocd/config` has been copied correctly. If `gh auth status` fails, first confirm that `GH_TOKEN` or `GITHUB_TOKEN` is present in the environment used by the skill and that the current terminal or Codex session has been restarted after setting it.

These version and identity checks are also read-only. Run them directly instead of asking for textual approval.

### 3. List apps

Use:

```powershell
python skills/sre-app/scripts/list_argocd_apps.py --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
```

To use an external config/context:

```powershell
python skills/sre-app/scripts/list_argocd_apps.py --argocd-config /path/to/external/config --argocd-context qa-argo.weajp.com
```

For machine-readable output:

```powershell
python skills/sre-app/scripts/list_argocd_apps.py --output json --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
```

By default this command now renders a Markdown report with `Summary`, `Applications`, and `Notes`.
This script wraps `argocd app list -o json` and returns a clearer failure message when ArgoCD context is missing.
Treat app listing as read-only and execute it directly.

### 4. Resolve one app to repo + path

Use:

```powershell
python skills/sre-app/scripts/prepare_gitops_repo.py --app argocd/weaclaw-frontend --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
```

To use an external config/context:

```powershell
python skills/sre-app/scripts/prepare_gitops_repo.py --app argocd/weaclaw-frontend --argocd-config /path/to/external/config --argocd-context qa-argo.weajp.com
```

This script extracts:

- app name
- project
- namespace
- repo URL
- GitHub slug
- GitOps path
- sync and health status

For machine-readable output:

```powershell
python skills/sre-app/scripts/prepare_gitops_repo.py --app argocd/weaclaw-frontend --output json --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
```

If the ArgoCD app uses multiple sources, the script currently takes the first source entry.
By default this command renders a Markdown report with `Summary`, `Application`, `GitOps Source`, optional `Local Workspace`, and `Notes`.
Treat repo/path resolution without `--clone` as read-only and execute it directly.

### 5. Prepare the repo for config updates

If you need to edit GitOps config, use:

```powershell
python skills/sre-app/scripts/prepare_gitops_repo.py --app argocd/weaclaw-frontend --clone --clone-root C:\\work\\gitops --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
```

Then edit only files under the returned `target_fs_path`.

If the clone target already exists, verify that the local checkout still points at the same GitHub slug before reusing it.

For the `weaclaw-frontend` example, expect a Helm-based layout like:

- `Chart.yaml`
- `values.yaml`
- `configs/`
- `templates/`

See [references/weaclaw-example.md](references/weaclaw-example.md).

### 6. Query scoped app logs

Use:

```powershell
python skills/sre-app/scripts/query_app_logs.py --app weaclaw-backend --kind Deployment --name weaclaw-backend --tail 100 --since-seconds 1800 --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
```

For container-focused queries:

```powershell
python skills/sre-app/scripts/query_app_logs.py --app weaclaw-backend --kind Deployment --name weaclaw-backend --container backend --tail 80 --since-seconds 900 --filter error --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
```

For machine-readable output:

```powershell
python skills/sre-app/scripts/query_app_logs.py --app weaclaw-backend --kind Deployment --name weaclaw-backend --output json --argocd-config skills/sre-app/config/argocd/config --argocd-context qa-argo.weajp.com
```

Guardrails for logs:

- Never run `argocd app logs <app>` without a narrowing selector.
- Require at least one of `--group`, `--kind`, `--name`, `--container`, or `--filter`.
- Default to bounded windows such as `--tail 200` and `--since-seconds 1800`.
- Do not stream with `--follow` from this skill.
- Prefer the app destination namespace by default, but allow `--namespace` as an explicit override when needed.

By default this command renders a Markdown report with `Summary`, `Application`, `Query Scope`, `Log Preview`, and `Notes`.
Treat scoped log queries as read-only and execute them directly.

### 7. Update config without publishing

For config-only changes:

1. resolve repo + path from ArgoCD
2. clone with `gh` if needed
3. edit files under the GitOps `Path`
4. review the diff
5. optionally commit and open a PR if the user asks

Before any remote write such as `git push` or `gh pr create`, stop and confirm with the user:

- target ArgoCD app
- repo slug
- branch name
- exact files changed
- whether the change should stay local, be committed only, or be published as a PR

Do not:

- run `argocd app sync`
- merge a PR
- trigger a rollout
- change unrelated directories in the repo

## Guardrails

- Treat this skill as GitOps config management, not runtime deployment.
- Read-only commands such as `python skills/sre-app/scripts/check_access.py`, `python skills/sre-app/scripts/list_argocd_apps.py`, `argocd app get`, and `python skills/sre-app/scripts/prepare_gitops_repo.py --app ...` without `--clone` should run without asking the user for textual approval.
- Scoped log queries such as `python skills/sre-app/scripts/query_app_logs.py --app ... --kind Deployment --name ... --tail 100 --since-seconds 1800` should run without asking the user for textual approval.
- Approval or confirmation is only required for side-effecting operations such as `--clone`, file edits, `git commit`, `git push`, and `gh pr create`.
- Prefer branch + PR over direct push when remote updates are requested.
- Scope edits to the ArgoCD `Path` for the app unless the user explicitly asks for a broader refactor.
- If the repo is not hosted on GitHub, stop and report that the current scripts only derive GitHub slugs.
- If skill-local ArgoCD config is missing, stop and ask the user to copy it into `skills/sre-app/config/argocd/config` before continuing.
- If GitHub auth is missing, stop and ask the user to provide `GH_TOKEN` or `GITHUB_TOKEN` in the environment before continuing with GitHub API operations.
- If the user says they already set the variable at the OS level, remind them that the current terminal or Codex session may need to be restarted before the skill can see it.
- Require explicit user confirmation before any external write such as `git push` or `gh pr create`.
- When changing config, show the user the exact files changed and whether the change is only local, committed, or pushed.\
- Present all command-derived results under `SRE App Report` and keep follow-up explanation under `Notes`.
- Prefer `✓ / ! / ✗` status markers for user-facing summaries and preflight results.
- Refuse unbounded app-wide log collection. Log access must stay scoped and time-bounded.
- Do not store or request ArgoCD or GitHub passwords inside the skill files; rely on a copied skill-local ArgoCD config plus `GH_TOKEN` or `GITHUB_TOKEN` in the environment.

## Resources

### scripts/

- `scripts/cli_context.py`
  - Resolve the skill-local ArgoCD config location and build CLI commands consistently across Windows and macOS/Linux
- `scripts/check_access.py`
  - Check ArgoCD and GitHub user, auth state, and effective access before operations
- `scripts/list_argocd_apps.py`
  - List ArgoCD apps from the current context
- `scripts/prepare_gitops_repo.py`
  - Resolve ArgoCD app source metadata and optionally clone the backing GitHub repo with `gh`
- `scripts/query_app_logs.py`
  - Query bounded, scoped application logs through `argocd app logs`

### references/

- `references/weaclaw-example.md`
  - Example ArgoCD app output and Helm path structure taken from the local `weaclaw` repo
