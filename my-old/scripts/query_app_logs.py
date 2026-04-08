#!/usr/bin/env python3
import argparse
import json
import sys

from cli_context import build_argocd_command, run_command
from markdown_output import (
    format_markdown_code_block,
    format_markdown_link,
    format_status_line,
    format_text_value,
    render_report,
)
from prepare_gitops_repo import get_app_payload


DEFAULT_TAIL = 200
MAX_TAIL = 500
DEFAULT_SINCE_SECONDS = 1800
MAX_SINCE_SECONDS = 86400


def selected_scope(args: argparse.Namespace) -> dict[str, str]:
    return {
        "group": args.group,
        "kind": args.kind,
        "name": args.name,
        "container": args.container,
        "filter": args.filter,
    }


def validate_scope(args: argparse.Namespace) -> dict[str, str]:
    scope = selected_scope(args)
    if not any(scope.values()):
        raise RuntimeError(
            "Refusing to query all app logs. Provide at least one of `--group`, `--kind`, `--name`, `--container`, or `--filter`."
        )
    if args.follow:
        raise RuntimeError(
            "Streaming logs is disabled in this skill. Use bounded log windows with `--tail` and `--since-seconds` instead."
        )
    if args.match_case and not args.filter:
        raise RuntimeError("`--match-case` requires `--filter`.")
    if args.tail < 1 or args.tail > MAX_TAIL:
        raise RuntimeError(f"`--tail` must be between 1 and {MAX_TAIL}.")
    if args.since_seconds < 1 or args.since_seconds > MAX_SINCE_SECONDS:
        raise RuntimeError(f"`--since-seconds` must be between 1 and {MAX_SINCE_SECONDS}.")
    return scope


def app_summary(payload: dict) -> dict:
    status = payload.get("status", {})
    spec = payload.get("spec", {})
    destination = spec.get("destination", {})
    summary = status.get("summary", {})
    source = spec.get("source") or (spec.get("sources") or [{}])[0]

    return {
        "app_name": payload.get("metadata", {}).get("name", ""),
        "project": spec.get("project", ""),
        "namespace": destination.get("namespace", ""),
        "sync_status": status.get("sync", {}).get("status", ""),
        "health_status": status.get("health", {}).get("status", ""),
        "argocd_url": (summary.get("externalURLs") or [""])[0],
        "path": source.get("path", ""),
    }


def build_logs_command(
    app_name: str,
    *,
    namespace: str = "",
    group: str = "",
    kind: str = "",
    name: str = "",
    container: str = "",
    filter_text: str = "",
    match_case: bool = False,
    previous: bool = False,
    tail: int = DEFAULT_TAIL,
    since_seconds: int = DEFAULT_SINCE_SECONDS,
    argocd_config: str | None = None,
    argocd_context: str | None = None,
) -> list[str]:
    subcommand = ["app", "logs", app_name, "--tail", str(tail), "--since-seconds", str(since_seconds)]
    if namespace:
        subcommand.extend(["--namespace", namespace])
    if group:
        subcommand.extend(["--group", group])
    if kind:
        subcommand.extend(["--kind", kind])
    if name:
        subcommand.extend(["--name", name])
    if container:
        subcommand.extend(["--container", container])
    if filter_text:
        subcommand.extend(["--filter", filter_text])
    if match_case:
        subcommand.append("--match-case")
    if previous:
        subcommand.append("--previous")
    return build_argocd_command(
        subcommand,
        argocd_config=argocd_config,
        argocd_context=argocd_context,
    )


def get_logs(
    app_name: str,
    *,
    namespace: str = "",
    group: str = "",
    kind: str = "",
    name: str = "",
    container: str = "",
    filter_text: str = "",
    match_case: bool = False,
    previous: bool = False,
    tail: int = DEFAULT_TAIL,
    since_seconds: int = DEFAULT_SINCE_SECONDS,
    argocd_config: str | None = None,
    argocd_context: str | None = None,
) -> str:
    result = run_command(
        build_logs_command(
            app_name,
            namespace=namespace,
            group=group,
            kind=kind,
            name=name,
            container=container,
            filter_text=filter_text,
            match_case=match_case,
            previous=previous,
            tail=tail,
            since_seconds=since_seconds,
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
        raise RuntimeError(stderr or f"argocd app logs failed for {app_name}.")
    return result.stdout.strip()


def build_payload(args: argparse.Namespace) -> dict:
    scope = validate_scope(args)
    app_payload = get_app_payload(
        args.app,
        argocd_config=args.argocd_config or None,
        argocd_context=args.argocd_context or None,
    )
    summary = app_summary(app_payload)
    namespace = args.namespace or summary["namespace"]
    logs = get_logs(
        args.app,
        namespace=namespace,
        group=args.group,
        kind=args.kind,
        name=args.name,
        container=args.container,
        filter_text=args.filter,
        match_case=args.match_case,
        previous=args.previous,
        tail=args.tail,
        since_seconds=args.since_seconds,
        argocd_config=args.argocd_config or None,
        argocd_context=args.argocd_context or None,
    )
    return {
        "app": summary,
        "scope": {
            **scope,
            "namespace": namespace,
            "tail": args.tail,
            "since_seconds": args.since_seconds,
            "previous": args.previous,
            "match_case": args.match_case,
        },
        "logs": logs,
    }


def render_markdown_report(payload: dict) -> str:
    app = payload["app"]
    scope = payload["scope"]
    logs = payload["logs"]
    line_count = len(logs.splitlines()) if logs else 0

    summary = [
        format_status_line("Result", "PASS"),
        format_text_value("App", app.get("app_name", "")),
        format_text_value("Namespace", scope.get("namespace", "")),
        format_text_value("Tail", str(scope.get("tail", DEFAULT_TAIL))),
        format_text_value("Since seconds", str(scope.get("since_seconds", DEFAULT_SINCE_SECONDS))),
        format_text_value("Returned lines", str(line_count), empty_label="0"),
    ]

    application = [
        format_text_value("Project", app.get("project", "")),
        format_text_value("Sync", app.get("sync_status", "")),
        format_text_value("Health", app.get("health_status", "")),
        format_text_value("Path", app.get("path", "")),
    ]
    if app.get("argocd_url"):
        application.append(format_markdown_link("ArgoCD URL", app["argocd_url"]))
    else:
        application.append(format_text_value("ArgoCD URL", "", empty_label="unavailable", marker="!"))

    query_scope = [
        format_text_value("Namespace", scope.get("namespace", "")),
        format_text_value("Group", scope.get("group", ""), empty_label="not set", marker="✓" if scope.get("group") else "!"),
        format_text_value("Kind", scope.get("kind", ""), empty_label="not set", marker="✓" if scope.get("kind") else "!"),
        format_text_value("Name", scope.get("name", ""), empty_label="not set", marker="✓" if scope.get("name") else "!"),
        format_text_value("Container", scope.get("container", ""), empty_label="not set", marker="✓" if scope.get("container") else "!"),
        format_text_value("Filter", scope.get("filter", ""), empty_label="not set", marker="✓" if scope.get("filter") else "!"),
        format_text_value("Previous", str(scope.get("previous", False)).lower(), marker="✓" if scope.get("previous", False) else "!"),
    ]

    log_preview = [format_text_value("Returned lines", str(line_count), empty_label="0")]
    if logs:
        log_preview.extend(format_markdown_code_block("Log preview", logs))
    else:
        log_preview.append(format_text_value("Log preview", "", empty_label="no log lines returned", marker="!"))

    notes = [
        "This skill refuses unbounded app-wide log queries; keep using `--group`, `--kind`, `--name`, `--container`, or `--filter` to scope the request.",
        "Use smaller `--tail` and `--since-seconds` values first when narrowing down noisy incidents.",
        "Use `--output json` if you need the raw machine-readable payload.",
    ]

    return render_report(
        [
            ("Summary", summary),
            ("Application", application),
            ("Query Scope", query_scope),
            ("Log Preview", log_preview),
        ],
        notes=notes,
    )


def render_error_report(error: str, *, app_name: str) -> str:
    return render_report(
        [
            ("Summary", [format_status_line("Query logs", "FAIL")]),
            ("Request", [format_text_value("App", app_name)]),
            ("Failure", [format_text_value("Reason", error, marker="✗")]),
        ],
        notes=[
            "This log command only supports bounded, scoped queries. Add selectors such as `--kind`, `--name`, or `--filter` and retry.",
        ],
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Query scoped application logs through `argocd app logs` with safety limits."
    )
    parser.add_argument("--app", required=True, help="App name, for example weaclaw-backend")
    parser.add_argument("--group", default="", help="Resource group selector for argocd app logs.")
    parser.add_argument("--kind", default="", help="Resource kind selector for argocd app logs.")
    parser.add_argument("--name", default="", help="Resource name selector for argocd app logs.")
    parser.add_argument("--namespace", default="", help="Namespace override. Defaults to the app destination namespace.")
    parser.add_argument("--container", default="", help="Container selector for argocd app logs.")
    parser.add_argument("--filter", default="", help="Substring filter applied by argocd app logs.")
    parser.add_argument("--match-case", action="store_true", help="Make `--filter` case-sensitive.")
    parser.add_argument("--previous", action="store_true", help="Return logs from the previously terminated container.")
    parser.add_argument("--follow", action="store_true", help="Reserved flag. Streaming is intentionally blocked in this skill.")
    parser.add_argument("--tail", type=int, default=DEFAULT_TAIL, help=f"Maximum lines to return. Default {DEFAULT_TAIL}, max {MAX_TAIL}.")
    parser.add_argument(
        "--since-seconds",
        type=int,
        default=DEFAULT_SINCE_SECONDS,
        help=f"Relative log window in seconds. Default {DEFAULT_SINCE_SECONDS}, max {MAX_SINCE_SECONDS}.",
    )
    parser.add_argument("--argocd-config", default="", help="Path to Argo CD config. Defaults to the skill-local config file.")
    parser.add_argument("--argocd-context", default="", help="Argo CD context name to use from the selected config.")
    parser.add_argument("--output", choices=["json", "markdown", "text"], default="markdown")
    args = parser.parse_args()

    try:
        payload = build_payload(args)
    except RuntimeError as error:
        print(render_error_report(str(error), app_name=args.app), file=sys.stderr)
        return 2

    if args.output == "json":
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(render_markdown_report(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
