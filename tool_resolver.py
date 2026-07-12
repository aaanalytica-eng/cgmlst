from __future__ import annotations

import os
import platform as platform_module
import shutil
import stat
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final


OS_ALIASES: Final[Mapping[str, tuple[str, ...]]] = {
    "linux": ("linux",),
    "windows": ("windows", "win"),
    "darwin": ("macos", "darwin", "osx"),
}
ARCH_ALIASES: Final[Mapping[str, tuple[str, ...]]] = {
    "x86_64": ("amd64", "x86_64", "x64"),
    "amd64": ("amd64", "x86_64", "x64"),
    "aarch64": ("arm64", "aarch64"),
    "arm64": ("arm64", "aarch64"),
}


@dataclass(frozen=True, slots=True)
class ToolPlatform:
    os_aliases: tuple[str, ...]
    arch_aliases: tuple[str, ...]
    exe_suffix: str


@dataclass(frozen=True, slots=True)
class ToolSearchRequest:
    name: str
    script_dir: Path
    explicit: Path | None
    tools_dir: Path | None
    env_var: str


def current_platform() -> ToolPlatform:
    system = platform_module.system().lower()
    machine = platform_module.machine().lower()
    os_aliases = OS_ALIASES.get(system, (system,))
    arch_aliases = ARCH_ALIASES.get(machine, (machine,))
    exe_suffix = ".exe" if "windows" in os_aliases or "win" in os_aliases else ""
    return ToolPlatform(os_aliases=os_aliases, arch_aliases=arch_aliases, exe_suffix=exe_suffix)


def resolve_tool(
    request: ToolSearchRequest,
    tool_platform: ToolPlatform | None = None,
) -> Path | None:
    platform_value = tool_platform or current_platform()
    explicit = _resolve_existing(request.explicit, platform_value)
    if explicit is not None:
        return explicit
    env_path = os.environ.get(request.env_var, "")
    env_resolved = _resolve_existing(Path(env_path) if env_path else None, platform_value)
    if env_resolved is not None:
        return env_resolved

    names = tuple(_candidate_names(request.name, platform_value))
    for root in _direct_roots(request):
        for name in names:
            candidate = _resolve_existing(root / name, platform_value)
            if candidate is not None:
                return candidate
    for root in _recursive_roots(request):
        for candidate in _recursive_candidates(root, names):
            resolved = _resolve_existing(candidate, platform_value)
            if resolved is not None:
                return resolved
    for name in names:
        found = shutil.which(name)
        if found:
            return Path(found).resolve()
    return None


def _candidate_names(name: str, tool_platform: ToolPlatform) -> Iterable[str]:
    emitted: set[str] = set()

    def emit(raw: str) -> Iterable[str]:
        if raw not in emitted:
            emitted.add(raw)
            yield raw

    for raw in emit(name + tool_platform.exe_suffix):
        yield raw
    if not tool_platform.exe_suffix:
        for raw in emit(name):
            yield raw
    for os_alias in tool_platform.os_aliases:
        for arch_alias in tool_platform.arch_aliases:
            for separator in ("-", "_"):
                base = f"{name}{separator}{os_alias}{separator}{arch_alias}"
                for raw in emit(base + tool_platform.exe_suffix):
                    yield raw
                if not tool_platform.exe_suffix:
                    for raw in emit(base):
                        yield raw
        for separator in ("-", "_"):
            base = f"{name}{separator}{os_alias}"
            for raw in emit(base + tool_platform.exe_suffix):
                yield raw
            if not tool_platform.exe_suffix:
                for raw in emit(base):
                    yield raw


def _direct_roots(request: ToolSearchRequest) -> tuple[Path, ...]:
    roots = [request.script_dir]
    if request.tools_dir is not None:
        roots.insert(0, request.tools_dir)
    bundled = request.script_dir / "tools"
    if bundled not in roots:
        roots.insert(0, bundled)
    return tuple(roots)


def _recursive_roots(request: ToolSearchRequest) -> tuple[Path, ...]:
    roots: list[Path] = []
    for candidate in (request.tools_dir, request.script_dir / "tools"):
        if candidate is not None and candidate.is_dir() and candidate not in roots:
            roots.append(candidate)
    return tuple(roots)


def _recursive_candidates(root: Path, names: tuple[str, ...]) -> Iterable[Path]:
    seen: set[Path] = set()
    for name in names:
        for candidate in root.rglob(name):
            if candidate not in seen:
                seen.add(candidate)
                yield candidate


def _resolve_existing(path: Path | None, tool_platform: ToolPlatform) -> Path | None:
    if path is None or not path.is_file():
        return None
    resolved = path.resolve()
    _ensure_executable(resolved, tool_platform)
    return resolved


def _ensure_executable(path: Path, tool_platform: ToolPlatform) -> None:
    if tool_platform.exe_suffix:
        return
    try:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        return
