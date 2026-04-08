#!/usr/bin/env python3
import argparse
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

from cli_context import build_argocd_command, run_command
from markdown_output import (
    format_markdown_link,
    format_status_line,
    format_text_value,
    render_report,
)


def extract_github_slug(repo_url: str) -> str:
    if repo_url.startswith("git@github.com:"):
        slug = repo_url.split("git@github.com:", 1)[1]
    else:
        parsed = urlparse(repo_url)
        if parsed.netloc.lower() != "github.com":
            raise RuntimeError(f"Only github.com repositories are supported right now: {repo_url}")
        slug = parsed.path.lstrip("/")

    if slug.endswith(".git"):
        slug = slug[:-4]

    if slug.count("/") != 1:
        raise RuntimeError(f"Could not derive GitHub slug from repo URL: {repo_url}")

    return slug


def get_app_payload(app_name: str, *, argocd_config: str | None = None, argocd_context: str | None = None) -> dict:
    result = run_command(
        build_argocd_command(
            ["app", "get", app_name, "-o", "json"],
            argocd_config=argocd_config,
            argocd_context=argocd_context,
        )
    )
    if result.returncode != 0:
        stderr = result.stderr.strip()
        if "current-context unset" in stderr:
            raise RuntimeError(
                "ArgoCD current context is unset for the active skill config. Copy your ArgoCD config into `config/argocd/config`, or pass `--argocd-config` / `--argocd-context`."
            )
        raise RuntimeError(stderr or f"argocd app get failed for {app_name}.")
    return json.loads(result.stdout)


def select_source(payload: dict) -> dict:
    spec = payload.get("spec", {})
    if "source" in spec:
        return spec["source"]
    sources = spec.get("sources") or []
    if not sources:
        raise RuntimeError("No ArgoCD source found in app spec.")
    return sources[0]


def source_count(payload: dict) -> int:
    spec = payload.get("spec", {})
    if "source" in spec:
        return 1
    return len(spec.get("sources") or [])


def clone_repo(slug: str, clone_root: Path) -> Path:
    clone_root.mkdir(parents=True, exist_ok=True)
    destination = clone_root / Path(*slug.split("/"))

    if destination.exists():
        if not destination.is_dir():
            raise RuntimeError(f"Clone destination exists but is not a directory: {destination}")

        remote_result = run_command(
            ["git", "-C", str(destination), "remote", "get-url", "origin"]
        )
        if remote_result.returncode != 0:
            raise RuntimeError(
                f"Clone destination already exists but does not look like a git checkout with origin configured: {destination}"
            )

        existing_origin = remote_result.stdout.strip()
        existing_slug = extract_github_slug(existing_origin)
        if existing_slug != slug:
            raise RuntimeError(
                f"Clone destination {destination} points to GitHub repo {existing_slug}, expected {slug}."
            )
        return destination

    destination.parent.mkdir(parents=True, exist_ok=True)
    result = run_command(
        ["gh", "repo", "clone", slug, str(destination)],
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"gh repo clone failed for {slug}.")

    return destination


def build_output(payload: dict, source: dict) -> dict:
    repo_url = source.get("repoURL", "")
    repo_slug = extract_github_slug(repo_url)
    destination = payload.get("spec", {}).get("destination", {})
    status = payload.get("status", {})
    sync_status = status.get("sync", {})
    health_status = status.get("health", {})
    external_urls = status.get("summary", {}).get("externalURLs") or []

    return {
        "app_name": payload.get("metadata", {}).get("name", ""),
        "project": payload.get("spec", {}).get("project", ""),
        "namespace": destination.get("namespace", ""),
        "repo_url": repo_url,
        "repo_slug": repo_slug,
        "path": source.get("path", ""),
        "source_count": source_count(payload),
        "target_revision": source.get("targetRevision", ""),
        "argocd_url": external_urls[0] if external_urls else "",
        "sync_status": sync_status.get("status", ""),
        "health_status": health_status.get("status", ""),
    }


def render_markdown_report(output: dict, *, clone_requested: bool) -> str:
    summary = [
        format_status_line("Result", "PASS"),
        format_text_value("App", output.get("app_name", "")),
        format_text_value("Repo", output.get("repo_slug", "")),
        format_text_value("Path", output.get("path", "")),
        format_text_value("Mode", "clone" if clone_requested else "inspect"),
    ]

    application = [
        format_text_value("Project", output.get("project", "")),
        format_text_value("Namespace", output.get("namespace", "")),
        format_text_value("Sync", output.get("sync_status", "")),
        format_text_value("Health", output.get("health_status", "")),
    ]
    if output.get("argocd_url"):
        application.append(format_markdown_link("ArgoCD URL", output["argocd_url"]))
    else:
        application.append(format_text_value("ArgoCD URL", "", empty_label="unavailable", marker="!"))

    gitops_source = [
        format_text_value("Repo URL", output.get("repo_url", "")),
        format_text_value("Repo slug", output.get("repo_slug", "")),
        format_text_value("Path", output.get("path", "")),
        format_text_value("Target revision", output.get("target_revision", "")),
    ]
    if output.get("source_count", 1) > 1:
        gitops_source.append(
            format_text_value(
                "Source selection",
                f"using first source of {output['source_count']}",
                marker="!",
            )
        )

    local_workspace: list[str] = []
    if output.get("repo_fs_path"):
        local_workspace.append(format_text_value("Repo path", output["repo_fs_path"]))
    if output.get("target_fs_path"):
        local_workspace.append(format_text_value("Target path", output["target_fs_path"]))

    notes = []
    if clone_requested:
        notes.append("Edit only files under the reported `Target path` before committing or opening a PR.")
    else:
        notes.append("Run again with `--clone` when you want a local checkout prepared for GitOps edits.")
    if output.get("source_count", 1) > 1:
        notes.append("This app has multiple ArgoCD sources; the report shows the first source entry only.")
    notes.append("Use `--output json` if you need the raw machine-readable payload.")

    return render_report(
        [
            ("Summary", summary),
            ("Application", application),
            ("GitOps Source", gitops_source),
            ("Local Workspace", local_workspace),
        ],
        notes=notes,
    )


def render_error_report(error: str, *, app_name: str, clone_requested: bool) -> str:
    notes = [
        "Confirm that the target app, ArgoCD config, and selected context are valid before retrying.",
    ]
    if clone_requested:
        notes.append("Clone mode was requested, so fix the lookup issue before preparing a local checkout.")
    return render_report(
        [
            ("Summary", [format_status_line("Resolve app", "FAIL")]),
            (
                "Request",
                [
                    format_text_value("App", app_name),
                    format_text_value("Mode", "clone" if clone_requested else "inspect"),
                ],
            ),
            ("Failure", [format_text_value("Reason", error, marker="✗")]),
        ],
        notes=notes,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Resolve an ArgoCD app to its GitHub repo/path and optionally clone the repo."
    )
    parser.add_argument("--app", required=True, help="App name, for example argocd/weaclaw-frontend")
    parser.add_argument("--clone", action="store_true", help="Clone the GitHub repo with gh if needed")
    parser.add_argument("--clone-root", default=os.getcwd(), help="Directory used as the clone root")
    parser.add_argument("--argocd-config", default="", help="Path to Argo CD config. Defaults to the skill-local config file.")
    parser.add_argument("--argocd-context", default="", help="Argo CD context name to use from the selected config.")
    parser.add_argument("--output", choices=["json", "markdown", "text"], default="markdown")
    args = parser.parse_args()

    try:
        payload = get_app_payload(
            args.app,
            argocd_config=args.argocd_config or None,
            argocd_context=args.argocd_context or None,
        )
        source = select_source(payload)
        output = build_output(payload, source)

        if args.clone:
            repo_path = clone_repo(
                output["repo_slug"],
                Path(args.clone_root),
            )
            output["repo_fs_path"] = str(repo_path)
            output["target_fs_path"] = str(repo_path / output["path"])

    except RuntimeError as error:
        print(
            render_error_report(str(error), app_name=args.app, clone_requested=args.clone),
            file=sys.stderr,
        )
        return 2

    if args.output == "text":
        print(render_markdown_report(output, clone_requested=args.clone))
    elif args.output == "json":
        print(json.dumps(output, indent=2, ensure_ascii=False))
    else:
        print(render_markdown_report(output, clone_requested=args.clone))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
