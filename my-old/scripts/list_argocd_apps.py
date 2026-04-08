#!/usr/bin/env python3
import argparse
import json
import sys

from cli_context import build_argocd_command, normalize_user_path, run_command
from markdown_output import (
    format_status_line,
    format_text_value,
    render_markdown_table,
    render_report,
)


def run_argocd_app_list(*, argocd_config: str | None = None, argocd_context: str | None = None) -> list[dict]:
    result = run_command(
        build_argocd_command(
            ["app", "list", "-o", "json"],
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
        raise RuntimeError(stderr or "argocd app list failed.")

    return json.loads(result.stdout)


def select_source(spec: dict) -> tuple[dict, int]:
    if "source" in spec:
        return spec["source"], 1

    sources = spec.get("sources") or []
    if not sources:
        return {}, 0

    return sources[0], len(sources)


def flatten_app(app: dict) -> dict:
    spec = app.get("spec", {})
    source, source_count = select_source(spec)
    status = app.get("status", {})
    sync = status.get("sync", {})
    health = status.get("health", {})
    destination = spec.get("destination", {})
    path = source.get("path", "")

    if source_count > 1:
        path = f"{path} [multi-source:{source_count}]".strip()

    return {
        "name": app.get("metadata", {}).get("name", ""),
        "project": spec.get("project", ""),
        "namespace": destination.get("namespace", ""),
        "repo": source.get("repoURL", ""),
        "path": path,
        "sync_status": sync.get("status", ""),
        "health_status": health.get("status", ""),
        "source_count": source_count,
    }


def render_state(value: str, *, healthy_value: str) -> str:
    rendered = value or "unknown"
    marker = "✓" if value == healthy_value else "!"
    return f"{marker} `{rendered}`"


def build_notes(*, item_count: int, filter_text: str, multi_source_count: int) -> list[str]:
    notes: list[str] = []
    if filter_text:
        notes.append(f"Showing apps whose names contain `{filter_text}`.")
    else:
        notes.append("Use `--filter` to narrow the list when you are looking for a specific app.")
    if multi_source_count:
        notes.append("Apps annotated with `[multi-source:N]` are using the first listed ArgoCD source path for display.")
    if item_count:
        notes.append("Use `--output json` if you need the raw machine-readable payload.")
    else:
        notes.append("No apps matched the current filter, so widen the filter or verify the selected ArgoCD context.")
    return notes


def render_markdown_report(
    items: list[dict],
    *,
    filter_text: str,
    argocd_config: str | None = None,
    argocd_context: str | None = None,
) -> str:
    resolved_config = normalize_user_path(argocd_config)
    unsynced_count = sum(1 for item in items if item.get("sync_status") != "Synced")
    unhealthy_count = sum(1 for item in items if item.get("health_status") != "Healthy")
    multi_source_count = sum(1 for item in items if item.get("source_count", 0) > 1)

    summary = [
        format_status_line("Result", "PASS" if items else "WARN"),
        format_text_value("Visible apps", str(len(items)), empty_label="0"),
        format_text_value("Filter", filter_text, empty_label="none", marker="✓"),
        format_text_value("Context", argocd_context, empty_label="default"),
        format_text_value("Config", str(resolved_config)),
        format_text_value("Out of sync", str(unsynced_count), empty_label="0", marker="!" if unsynced_count else "✓"),
        format_text_value("Unhealthy", str(unhealthy_count), empty_label="0", marker="!" if unhealthy_count else "✓"),
    ]

    applications: list[str] = []
    if items:
        rows = []
        for item in sorted(items, key=lambda row: row["name"]):
            rows.append(
                {
                    "name": f"`{item['name'] or 'unknown'}`",
                    "project": f"`{item['project'] or 'default'}`",
                    "namespace": f"`{item['namespace'] or 'default'}`",
                    "sync_status": render_state(item.get("sync_status", ""), healthy_value="Synced"),
                    "health_status": render_state(item.get("health_status", ""), healthy_value="Healthy"),
                    "path": f"`{item['path'] or 'empty'}`",
                }
            )
        applications.extend(
            render_markdown_table(
                [
                    ("name", "App"),
                    ("project", "Project"),
                    ("namespace", "Namespace"),
                    ("sync_status", "Sync"),
                    ("health_status", "Health"),
                    ("path", "Path"),
                ],
                rows,
            )
        )
    else:
        applications.append("- ! No ArgoCD apps matched the current request.")

    return render_report(
        [
            ("Summary", summary),
            ("Applications", applications),
        ],
        notes=build_notes(item_count=len(items), filter_text=filter_text, multi_source_count=multi_source_count),
    )


def render_error_report(error: str, *, argocd_config: str | None = None, argocd_context: str | None = None) -> str:
    resolved_config = normalize_user_path(argocd_config)
    return render_report(
        [
            ("Summary", [format_status_line("List apps", "FAIL")]),
            (
                "Request",
                [
                    format_text_value("Context", argocd_context, empty_label="default"),
                    format_text_value("Config", str(resolved_config)),
                ],
            ),
            ("Failure", [format_text_value("Reason", error, marker="✗")]),
        ],
        notes=[
            "Confirm that the selected ArgoCD config and context are valid, then rerun the list command.",
        ],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="List ArgoCD applications from the current context.")
    parser.add_argument("--output", choices=["markdown", "table", "json"], default="markdown")
    parser.add_argument("--filter", default="", help="Filter by substring in app name.")
    parser.add_argument("--argocd-config", default="", help="Path to Argo CD config. Defaults to the skill-local config file.")
    parser.add_argument("--argocd-context", default="", help="Argo CD context name to use from the selected config.")
    args = parser.parse_args()

    try:
        apps = run_argocd_app_list(
            argocd_config=args.argocd_config or None,
            argocd_context=args.argocd_context or None,
        )
    except RuntimeError as error:
        print(
            render_error_report(
                str(error),
                argocd_config=args.argocd_config or None,
                argocd_context=args.argocd_context or None,
            ),
            file=sys.stderr,
        )
        return 2

    rows = [flatten_app(app) for app in apps]
    if args.filter:
        needle = args.filter.lower()
        rows = [row for row in rows if needle in row["name"].lower()]

    if args.output == "json":
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    else:
        print(
            render_markdown_report(
                rows,
                filter_text=args.filter,
                argocd_config=args.argocd_config or None,
                argocd_context=args.argocd_context or None,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
