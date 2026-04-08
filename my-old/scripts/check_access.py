#!/usr/bin/env python3
import argparse
import json
import os
import sys

from prepare_gitops_repo import extract_github_slug, select_source
from cli_context import (
    build_argocd_command,
    normalize_user_path,
    probe_path,
    run_command,
)
from markdown_output import (
    format_check_line,
    format_markdown_code_block,
    format_status_line,
    format_text_value,
    render_report,
)

def run_checked_command(command: list[str], *, env: dict[str, str] | None = None) -> dict:
    try:
        result = run_command(command, env=env)
    except FileNotFoundError as exc:
        return {
            "ok": False,
            "stdout": "",
            "stderr": str(exc),
            "returncode": 127,
        }

    return {
        "ok": result.returncode == 0,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "returncode": result.returncode,
    }


def command_message(result: dict, fallback: str) -> str:
    return result["stderr"].strip() or result["stdout"].strip() or fallback


def parse_json(result: dict, fallback: str) -> tuple[dict | list | None, str]:
    if not result["ok"]:
        return None, command_message(result, fallback)

    try:
        return json.loads(result["stdout"]), ""
    except json.JSONDecodeError:
        return None, f"Failed to parse JSON output for command result: {fallback}"


def get_environment_status() -> dict:
    git_result = run_checked_command(["git", "--version"])
    argocd_result = run_checked_command(["argocd", "version", "--client"])
    gh_result = run_checked_command(["gh", "--version"])

    return {
        "python": {
            "available": True,
            "path": sys.executable,
            "version": sys.version.split()[0],
        },
        "git": {
            "available": git_result["ok"],
            "version": git_result["stdout"].strip(),
            "error": "" if git_result["ok"] else command_message(git_result, "git is unavailable."),
        },
        "argocd": {
            "available": argocd_result["ok"],
            "version": argocd_result["stdout"].strip(),
            "error": "" if argocd_result["ok"] else command_message(argocd_result, "argocd is unavailable."),
        },
        "gh": {
            "available": gh_result["ok"],
            "version": gh_result["stdout"].splitlines()[0] if gh_result["stdout"].strip() else "",
            "error": "" if gh_result["ok"] else command_message(gh_result, "gh is unavailable."),
        },
    }


def parse_current_context(raw_text: str) -> str:
    for line in raw_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("*"):
            parts = stripped.split()
            if len(parts) >= 2:
                return parts[1]
    return ""


def argocd_setup_message(config_path: str) -> str:
    return (
        f"Skill-local ArgoCD config is not ready. Copy your ArgoCD config file to `{config_path}` "
        "before running checks in the sandbox."
    )


def gh_setup_message() -> str:
    return (
        "GitHub token is not ready. Set `GH_TOKEN` or `GITHUB_TOKEN` in the current shell, user environment variables, or system environment variables before running checks in the sandbox. If you just added it, restart the terminal or Codex session first."
    )


def github_token_source() -> tuple[str, bool]:
    if "GH_TOKEN" in os.environ and os.environ["GH_TOKEN"]:
        return "GH_TOKEN", True
    if "GITHUB_TOKEN" in os.environ and os.environ["GITHUB_TOKEN"]:
        return "GITHUB_TOKEN", True
    return "none", False


def sanitize_gh_auth_status(raw_text: str) -> str:
    lines: list[str] = []
    for line in raw_text.splitlines():
        stripped = line.rstrip()
        if not stripped:
            continue
        if stripped.lstrip().lower().startswith("- token:"):
            continue
        lines.append(stripped)
    return "\n".join(lines).strip() or raw_text.strip()


def get_argocd_status(
    app_name: str | None,
    *,
    argocd_config: str | None = None,
    argocd_context: str | None = None,
) -> dict:
    resolved_config = normalize_user_path(argocd_config)
    config_state, config_probe_error = probe_path(resolved_config)
    status: dict = {
        "cli_available": False,
        "config_path": str(resolved_config),
        "config_state": config_state,
        "config_probe_error": config_probe_error,
        "requested_context": argocd_context or "",
        "authenticated": False,
        "current_context": "",
        "current_user": "",
        "groups": [],
        "capabilities": {},
        "target_app": {},
        "errors": [],
    }

    version_result = run_checked_command(
        build_argocd_command(
            ["version", "--client"],
            argocd_config=str(resolved_config),
            argocd_context=argocd_context,
        )
    )
    status["cli_available"] = version_result["ok"]
    if not version_result["ok"]:
        status["errors"].append(command_message(version_result, "argocd CLI is unavailable."))
        return status

    if config_state != "present":
        status["errors"].append(argocd_setup_message(str(resolved_config)))
        return status

    context_result = run_checked_command(
        build_argocd_command(
            ["context"],
            argocd_config=str(resolved_config),
            argocd_context=argocd_context,
        )
    )
    if context_result["ok"]:
        status["current_context"] = parse_current_context(context_result["stdout"])
    else:
        status["errors"].append(command_message(context_result, "Failed to read ArgoCD context."))

    user_result = run_checked_command(
        build_argocd_command(
            ["account", "get-user-info", "-o", "json"],
            argocd_config=str(resolved_config),
            argocd_context=argocd_context,
        )
    )
    user_info, user_error = parse_json(user_result, "Failed to read ArgoCD account user info.")
    if user_info:
        status["authenticated"] = True
        status["current_user"] = user_info.get("username", "")
        status["groups"] = user_info.get("groups") or []
    else:
        status["errors"].append(user_error)

    app_list_result = run_checked_command(
        build_argocd_command(
            ["app", "list", "-o", "json"],
            argocd_config=str(resolved_config),
            argocd_context=argocd_context,
        )
    )
    app_list, app_list_error = parse_json(app_list_result, "argocd app list failed.")
    if isinstance(app_list, list):
        status["capabilities"]["list_apps"] = {
            "allowed": True,
            "visible_app_count": len(app_list),
        }
    else:
        status["capabilities"]["list_apps"] = {
            "allowed": False,
            "error": app_list_error,
        }

    if app_name:
        app_get_result = run_checked_command(
            build_argocd_command(
                ["app", "get", app_name, "-o", "json"],
                argocd_config=str(resolved_config),
                argocd_context=argocd_context,
            )
        )
        payload, app_get_error = parse_json(app_get_result, f"argocd app get failed for {app_name}.")
        if isinstance(payload, dict):
            source = select_source(payload)
            status["capabilities"]["get_app"] = {
                "allowed": True,
                "app": app_name,
            }
            summary = payload.get("status", {}).get("summary", {})
            sync = payload.get("status", {}).get("sync", {})
            health = payload.get("status", {}).get("health", {})
            status["target_app"] = {
                "app": app_name,
                "project": payload.get("spec", {}).get("project", ""),
                "namespace": payload.get("spec", {}).get("destination", {}).get("namespace", ""),
                "repo_url": source.get("repoURL", ""),
                "path": source.get("path", ""),
                "target_revision": source.get("targetRevision", ""),
                "sync_status": sync.get("status", ""),
                "health_status": health.get("status", ""),
                "argocd_url": (summary.get("externalURLs") or [""])[0],
            }
        else:
            status["capabilities"]["get_app"] = {
                "allowed": False,
                "app": app_name,
                "error": app_get_error,
            }

    return status


def resolve_repo_slug(app_name: str | None, explicit_repo: str | None, argocd_status: dict) -> tuple[str, str]:
    if explicit_repo:
        return explicit_repo, ""

    if not app_name:
        return "", ""

    repo_url = argocd_status.get("target_app", {}).get("repo_url", "")
    if not repo_url:
        return "", "Could not derive GitHub repo from the target app."

    try:
        return extract_github_slug(repo_url), ""
    except RuntimeError as error:
        return "", str(error)


def get_permission_level(permissions: dict) -> str:
    for key in ["admin", "maintain", "push", "triage", "pull"]:
        if permissions.get(key):
            return key
    return "none"


def get_github_status(repo_slug: str | None) -> dict:
    token_source, token_present = github_token_source()
    status: dict = {
        "cli_available": False,
        "token_source": token_source,
        "token_present": token_present,
        "authenticated": False,
        "host": "github.com",
        "current_user": "",
        "auth_status": "",
        "repo_permissions": {},
        "errors": [],
    }

    version_result = run_checked_command(["gh", "--version"])
    status["cli_available"] = version_result["ok"]
    if not version_result["ok"]:
        status["errors"].append(command_message(version_result, "gh CLI is unavailable."))
        return status

    if not token_present:
        status["errors"].append(gh_setup_message())
        status["auth_status"] = gh_setup_message()
        if repo_slug:
            status["repo_permissions"] = {
                "repo": repo_slug,
                "allowed": False,
                "error": gh_setup_message(),
            }
        return status

    auth_status_result = run_checked_command(["gh", "auth", "status"])
    status["auth_status"] = sanitize_gh_auth_status(
        command_message(auth_status_result, "gh auth status returned no output.")
    )
    if not auth_status_result["ok"]:
        status["errors"].append(status["auth_status"])

    user_result = run_checked_command(["gh", "api", "user"])
    user_info, user_error = parse_json(user_result, "Failed to query GitHub user via gh API.")
    if isinstance(user_info, dict):
        status["authenticated"] = True
        status["current_user"] = user_info.get("login", "")
    else:
        status["errors"].append(user_error)

    if repo_slug:
        repo_result = run_checked_command(["gh", "api", f"repos/{repo_slug}"])
        repo_info, repo_error = parse_json(repo_result, f"Failed to query repo metadata for {repo_slug}.")
        if isinstance(repo_info, dict):
            permissions = repo_info.get("permissions") or {}
            status["repo_permissions"] = {
                "repo": repo_slug,
                "allowed": True,
                "private": repo_info.get("private", False),
                "default_branch": repo_info.get("default_branch", ""),
                "permissions": permissions,
                "permission_level": get_permission_level(permissions),
            }
        else:
            status["repo_permissions"] = {
                "repo": repo_slug,
                "allowed": False,
                "error": repo_error,
            }

    return status


def readiness_status(ok: bool, warning: bool = False) -> str:
    if ok:
        return "PASS"
    if warning:
        return "WARN"
    return "FAIL"


def format_config_state_line(label: str, state: str) -> str:
    if state == "present":
        marker = "✓"
    elif state in {"missing", "inaccessible"}:
        marker = "!"
    else:
        marker = "!"
    return format_text_value(label, state, marker=marker)


def append_unique(items: list[str], value: str) -> None:
    if value not in items:
        items.append(value)


def build_readiness(payload: dict, app_name: str | None, repo_slug: str, repo_slug_error: str) -> dict:
    env = payload["environment"]
    argocd = payload["argocd"]
    github = payload["github"]

    blockers: list[str] = []
    warnings: list[str] = []

    argocd_required = bool(app_name)
    list_apps_allowed = argocd["capabilities"].get("list_apps", {}).get("allowed", False)
    get_app_allowed = argocd["capabilities"].get("get_app", {}).get("allowed", False)
    if argocd_required:
        argocd_read_ok = list_apps_allowed and get_app_allowed
    else:
        argocd_read_ok = list_apps_allowed

    read_only_status = readiness_status(argocd_read_ok)
    if read_only_status == "FAIL":
        if not env["argocd"]["available"]:
            append_unique(blockers, "argocd CLI is unavailable.")
        elif argocd["config_state"] != "present":
            append_unique(blockers, argocd_setup_message(argocd["config_path"]))
        elif not argocd["authenticated"]:
            append_unique(blockers, "ArgoCD authentication or current context is not ready.")
        else:
            append_unique(blockers, "ArgoCD read access to the target app is incomplete.")

    repo_context_warning = "No target repo was provided, so local edit and PR readiness could not be evaluated."
    repo_access_ok = bool(repo_slug) and github.get("repo_permissions", {}).get("allowed", False)
    local_edit_ok = env["git"]["available"] and repo_access_ok and (not argocd_required or read_only_status == "PASS")
    local_edit_warn = not local_edit_ok and (
        (not argocd_required and env["git"]["available"])
        or (argocd_required and read_only_status == "PASS")
    )
    local_edit_status = readiness_status(local_edit_ok, local_edit_warn)
    if local_edit_status == "WARN":
        if not env["git"]["available"]:
            append_unique(warnings, "git CLI is unavailable for local repo work.")
        elif not repo_slug:
            append_unique(warnings, repo_context_warning)
        elif repo_slug_error:
            append_unique(warnings, repo_slug_error)
        elif not github["token_present"]:
            append_unique(warnings, gh_setup_message())
        elif not github["authenticated"]:
            append_unique(warnings, "GitHub authentication is not ready for repo access.")
        elif not repo_access_ok:
            append_unique(warnings, "GitHub repo metadata could not be read for the target repo.")

    permission_level = github.get("repo_permissions", {}).get("permission_level", "none")
    pr_ok = local_edit_ok and permission_level in {"push", "maintain", "admin"}
    pr_warn = local_edit_status != "FAIL" and not pr_ok
    pr_status = readiness_status(pr_ok, pr_warn)
    if pr_status == "WARN":
        if not repo_slug:
            append_unique(warnings, repo_context_warning)
        elif not github["token_present"]:
            append_unique(warnings, gh_setup_message())
        elif not github["authenticated"]:
            append_unique(warnings, "GitHub authentication is not ready for PR operations.")
        elif permission_level in {"pull", "triage", "none"}:
            append_unique(warnings, f"GitHub repo permission level is `{permission_level}`, which is not enough for PR/push workflows.")

    if repo_slug:
        base_ready = local_edit_status
    else:
        base_ready = read_only_status

    if base_ready == "FAIL":
        overall = "FAIL"
    elif local_edit_status == "WARN" or pr_status == "WARN" or read_only_status == "WARN":
        overall = "WARN"
    else:
        overall = "PASS"

    return {
        "overall": overall,
        "modes": {
            "read_only_ready": read_only_status,
            "local_edit_ready": local_edit_status,
            "pr_ready": pr_status,
        },
        "blockers": blockers,
        "warnings": warnings,
    }


def build_notes(payload: dict) -> list[str]:
    readiness = payload["execution_readiness"]
    argocd = payload["argocd"]
    github = payload["github"]
    notes: list[str] = []

    if readiness["blockers"]:
        notes.append(readiness["blockers"][0])
        if argocd["config_state"] != "present":
            notes.append(f"Copy your ArgoCD config into `{argocd['config_path']}` and rerun preflight.")
        elif not argocd["authenticated"]:
            notes.append("Refresh the ArgoCD login or verify the selected context, then rerun preflight.")
        elif not github["token_present"]:
            notes.append("Set `GH_TOKEN` or `GITHUB_TOKEN`, then restart the current terminal or Codex session before retrying.")
    else:
        if readiness["warnings"]:
            notes.append(readiness["warnings"][0])
            notes.append("Read-only inspection is available, but the higher-level GitOps workflow is not fully ready yet.")
        elif readiness["modes"]["pr_ready"] == "PASS":
            notes.append("Read-only checks, local GitOps edits, and PR workflows are all ready.")
        elif readiness["modes"]["local_edit_ready"] == "PASS":
            notes.append("Read-only inspection and local GitOps edits are ready.")
        else:
            notes.append("Read-only inspection is ready.")

    notes.append("Use `--output json` if you need the raw machine-readable report.")
    return notes


def format_markdown_report(payload: dict) -> str:
    readiness = payload["execution_readiness"]
    resolved_repo = payload.get("resolved_repo", {})
    summary = [
        format_status_line("Overall", readiness["overall"]),
        format_status_line("Read-only", readiness["modes"]["read_only_ready"]),
        format_status_line("Local edit", readiness["modes"]["local_edit_ready"]),
        format_status_line("PR ready", readiness["modes"]["pr_ready"]),
    ]
    if payload["argocd"].get("target_app", {}).get("app"):
        summary.append(format_text_value("Target app", payload["argocd"]["target_app"]["app"]))
    if resolved_repo.get("repo_slug"):
        summary.append(format_text_value("Target repo", resolved_repo["repo_slug"]))

    environment = payload["environment"]
    environment_lines = [
        format_check_line("python", environment["python"]["available"], success_detail=environment["python"]["version"]),
        format_check_line(
            "git",
            environment["git"]["available"],
            success_detail=environment["git"]["version"],
            failure_detail=environment["git"]["error"],
        ),
        format_check_line(
            "argocd",
            environment["argocd"]["available"],
            success_detail=(environment["argocd"]["version"].splitlines()[0] if environment["argocd"]["version"] else ""),
            failure_detail=environment["argocd"]["error"],
        ),
        format_check_line(
            "gh",
            environment["gh"]["available"],
            success_detail=environment["gh"]["version"],
            failure_detail=environment["gh"]["error"],
        ),
    ]

    argocd = payload["argocd"]
    argocd_identity = [
        format_check_line("ArgoCD CLI", argocd["cli_available"], success_empty="available"),
        format_check_line(
            "ArgoCD auth",
            argocd["authenticated"],
            success_empty="authenticated",
            failure_empty="not authenticated",
        ),
        format_text_value("Config", argocd["config_path"]),
        format_config_state_line("Config state", argocd["config_state"]),
    ]
    if argocd.get("config_probe_error"):
        argocd_identity.append(format_text_value("Config access", argocd["config_probe_error"], marker="!"))
    if argocd.get("requested_context"):
        argocd_identity.append(format_text_value("Requested context", argocd["requested_context"]))
    argocd_identity.append(format_text_value("Context", argocd["current_context"]))
    argocd_identity.append(format_text_value("User", argocd["current_user"]))
    if argocd.get("groups"):
        argocd_identity.append(format_text_value("Groups", ", ".join(argocd["groups"])))
    else:
        argocd_identity.append(format_text_value("Groups", "", empty_label="empty", marker="!"))
    if argocd.get("errors"):
        argocd_identity.append(format_text_value("Setup", argocd["errors"][0], marker="!"))

    list_apps = argocd.get("capabilities", {}).get("list_apps", {})
    argocd_access = [
        format_check_line(
            "`argocd app list`",
            list_apps.get("allowed", False),
            success_detail=str(list_apps.get("visible_app_count", "")),
            failure_detail=list_apps.get("error", ""),
            success_empty="ok",
            failure_empty="failed",
        )
    ]
    get_app = argocd.get("capabilities", {}).get("get_app")
    if get_app is not None:
        argocd_access.append(
            format_check_line(
                f"`argocd app get {get_app.get('app', '')}`",
                get_app.get("allowed", False),
                success_empty="ok",
                failure_detail=get_app.get("error", ""),
                failure_empty="failed",
            )
        )
    if argocd.get("target_app"):
        target_app = argocd["target_app"]
        argocd_access.extend(
            [
                format_text_value("Project", target_app.get("project", "")),
                format_text_value("Namespace", target_app.get("namespace", "")),
                format_text_value("Repo", target_app.get("repo_url", "")),
                format_text_value("Path", target_app.get("path", "")),
                format_text_value("Sync", target_app.get("sync_status", "")),
                format_text_value("Health", target_app.get("health_status", "")),
            ]
        )

    github = payload["github"]
    github_identity = [
        format_check_line("GitHub CLI", github["cli_available"], success_empty="available"),
        format_check_line(
            "GitHub auth",
            github["authenticated"],
            success_empty="authenticated",
            failure_empty="not authenticated",
        ),
        format_text_value("Token source", github["token_source"]),
        format_text_value("Token present", str(github["token_present"]).lower(), marker="✓" if github["token_present"] else "!"),
        format_text_value("User", github["current_user"]),
    ]
    if "\n" in github["auth_status"]:
        github_identity.extend(
            format_markdown_code_block(
                "`gh auth status`",
                github["auth_status"],
                marker="✓" if github["authenticated"] else "✗",
            )
        )
    else:
        github_identity.append(
            format_text_value(
                "`gh auth status`",
                github["auth_status"],
                empty_label="empty",
                marker="✓" if github["authenticated"] else "✗",
            )
        )
    if github.get("errors"):
        github_identity.append(format_text_value("Setup", github["errors"][0], marker="!"))

    github_repo_access: list[str] = []
    if github.get("repo_permissions"):
        repo_permissions = github["repo_permissions"]
        github_repo_access.extend(
            [
                format_text_value("Repo", repo_permissions.get("repo", "")),
                format_check_line(
                    "Repo access",
                    repo_permissions.get("allowed", False),
                    success_empty="available",
                    failure_detail=repo_permissions.get("error", ""),
                    failure_empty="failed",
                ),
            ]
        )
        if repo_permissions.get("allowed", False):
            github_repo_access.extend(
                [
                    format_text_value("Default branch", repo_permissions.get("default_branch", "")),
                    format_text_value("Permission level", repo_permissions.get("permission_level", "")),
                    format_text_value(
                        "Private repo",
                        str(repo_permissions.get("private", False)).lower(),
                        marker="!" if repo_permissions.get("private", False) else "✓",
                    ),
                ]
            )
    else:
        github_repo_access.append(format_text_value("Repo", "", empty_label="not provided", marker="!"))

    readiness_lines = [
        format_status_line("Overall", readiness["overall"]),
        format_status_line("Read-only", readiness["modes"]["read_only_ready"]),
        format_status_line("Local edit", readiness["modes"]["local_edit_ready"]),
        format_status_line("PR ready", readiness["modes"]["pr_ready"]),
    ]

    blockers = [f"- ✗ {blocker}" for blocker in readiness["blockers"]]
    warnings = [f"- ! {warning}" for warning in readiness["warnings"]]

    resolved_repo_lines: list[str] = []
    if resolved_repo:
        resolved_repo_lines.append(format_text_value("Repo slug", resolved_repo.get("repo_slug", "")))
        if resolved_repo.get("error"):
            resolved_repo_lines.append(format_text_value("Derive error", resolved_repo["error"], marker="!"))

    return render_report(
        [
            ("Summary", summary),
            ("Environment", environment_lines),
            ("ArgoCD Identity", argocd_identity),
            ("ArgoCD Access", argocd_access),
            ("GitHub Identity", github_identity),
            ("GitHub Repo Access", github_repo_access),
            ("Execution Readiness", readiness_lines),
            ("Blockers", blockers),
            ("Warnings", warnings),
            ("Resolved Repo", resolved_repo_lines),
        ],
        notes=build_notes(payload),
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check ArgoCD and GitHub identity, auth status, effective access, and trial readiness before GitOps operations."
    )
    parser.add_argument("--app", help="ArgoCD app name, for example argocd/weaclaw-frontend")
    parser.add_argument("--repo", help="GitHub repo slug, for example owner/repo")
    parser.add_argument("--argocd-config", default="", help="Path to Argo CD config. Defaults to the skill-local config file.")
    parser.add_argument("--argocd-context", default="", help="Argo CD context name to use from the selected config.")
    parser.add_argument("--output", choices=["json", "markdown", "text"], default="markdown")
    args = parser.parse_args()

    environment = get_environment_status()
    argocd = get_argocd_status(
        args.app,
        argocd_config=args.argocd_config or None,
        argocd_context=args.argocd_context or None,
    )
    repo_slug, repo_slug_error = resolve_repo_slug(args.app, args.repo, argocd)
    github = get_github_status(repo_slug)
    payload = {
        "environment": environment,
        "argocd": argocd,
        "github": github,
        "execution_readiness": {},
    }
    payload["execution_readiness"] = build_readiness(payload, args.app, repo_slug, repo_slug_error)
    payload["resolved_repo"] = {
        "repo_slug": repo_slug,
        "error": repo_slug_error,
    }

    if args.output == "json":
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(format_markdown_report(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
