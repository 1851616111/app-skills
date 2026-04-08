#!/usr/bin/env python3
import os
import re
import subprocess
from pathlib import Path


def skill_root() -> Path:
    return Path(__file__).resolve().parent.parent


def local_config_root() -> Path:
    return skill_root() / "config"


def normalize_user_path(path_value: str | None, *, treat_as_dir: bool = False) -> Path:
    if not path_value:
        return default_argocd_config_path()

    normalized = path_value.strip()
    match = re.match(r"^/([a-zA-Z])/(.*)$", normalized)
    if os.name == "nt" and match:
        drive = match.group(1).upper()
        tail = match.group(2).replace("/", "\\")
        normalized = f"{drive}:\\{tail}"

    return Path(normalized).expanduser()


def default_argocd_config_path() -> Path:
    return local_config_root() / "argocd" / "config"


def probe_path(path: Path) -> tuple[str, str]:
    try:
        return ("present" if path.exists() else "missing"), ""
    except OSError as error:
        return "inaccessible", str(error)


def build_argocd_command(
    subcommand: list[str],
    *,
    argocd_config: str | Path | None = None,
    argocd_context: str | None = None,
) -> list[str]:
    config_path = normalize_user_path(str(argocd_config) if argocd_config else None)
    command = ["argocd", "--config", str(config_path)]
    if argocd_context:
        command.extend(["--argocd-context", argocd_context])
    command.extend(subcommand)
    return command

def run_command(command: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
