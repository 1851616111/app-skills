#!/usr/bin/env python3
from __future__ import annotations


STATUS_ICONS = {
    "PASS": "✓",
    "WARN": "!",
    "FAIL": "✗",
}


def status_icon(status: str) -> str:
    return STATUS_ICONS.get(status, "-")


def bool_icon(value: bool) -> str:
    return "✓" if value else "✗"


def sanitize_inline(value: object) -> str:
    return str(value).strip().replace("`", "'")


def inline_code(value: object, empty_label: str = "empty") -> str:
    text = sanitize_inline(value)
    if not text:
        text = empty_label
    return f"`{text}`"


def format_status_line(label: str, status: str, detail: str = "") -> str:
    suffix = f": {inline_code(detail)}" if detail else ""
    return f"- {status_icon(status)} {label}: {inline_code(status)}{suffix}"


def format_bool_line(label: str, value: bool, detail: str = "") -> str:
    suffix = f": {inline_code(detail)}" if detail else ""
    return f"- {bool_icon(value)} {label}: {inline_code('PASS' if value else 'FAIL')}{suffix}"


def format_check_line(
    label: str,
    ok: bool,
    *,
    success_detail: str = "",
    failure_detail: str = "",
    success_empty: str = "ready",
    failure_empty: str = "unavailable",
) -> str:
    marker = bool_icon(ok)
    detail = success_detail if ok else failure_detail
    empty_label = success_empty if ok else failure_empty
    return f"- {marker} {label}: {inline_code(detail, empty_label=empty_label)}"


def format_text_value(label: str, value: object, empty_label: str = "empty", marker: str | None = None) -> str:
    text = sanitize_inline(value)
    if marker is None:
        marker = "✓" if text else "!"
    return f"- {marker} {label}: {inline_code(text or empty_label, empty_label=empty_label)}"


def format_markdown_link(label: str, url: str, marker: str = "✓") -> str:
    return f"- {marker} {label}: [{sanitize_inline(url)}]({url})"


def format_markdown_code_block(label: str, content: str, marker: str = "✓", language: str = "text") -> list[str]:
    text = str(content).strip()
    if not text:
        return [f"- {marker} {label}: {inline_code('empty')}"]
    return [
        f"- {marker} {label}:",
        f"```{language}",
        text,
        "```",
    ]


def escape_table_cell(value: object, empty_label: str = "-") -> str:
    text = str(value).strip()
    if not text:
        text = empty_label
    return text.replace("|", "\\|").replace("\n", "<br>")


def render_markdown_table(columns: list[tuple[str, str]], rows: list[dict]) -> list[str]:
    header = "| " + " | ".join(label for _, label in columns) + " |"
    divider = "| " + " | ".join("---" for _ in columns) + " |"
    lines = [header, divider]
    for row in rows:
        cells = [escape_table_cell(row.get(key, "")) for key, _ in columns]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def render_report(sections: list[tuple[str, list[str]]], notes: list[str] | None = None) -> str:
    lines = ["**SRE App Report**", ""]
    for title, content in sections:
        if not content:
            continue
        lines.append(f"### {title}")
        lines.extend(content)
        lines.append("")

    lines.append("**Notes**")
    lines.append("")
    if notes:
        for note in notes:
            lines.append(f"- {note}")
    else:
        lines.append("- No additional notes.")

    return "\n".join(lines)
