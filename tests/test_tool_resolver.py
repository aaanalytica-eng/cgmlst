from __future__ import annotations

from pathlib import Path

from tool_resolver import ToolPlatform, ToolSearchRequest, resolve_tool


def test_resolve_tool_prefers_current_platform_bundle(tmp_path: Path) -> None:
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    linux_tool = tools_dir / "lexicmap-linux-amd64"
    windows_tool = tools_dir / "lexicmap-windows-amd64.exe"
    linux_tool.write_text("", encoding="utf-8")
    windows_tool.write_text("", encoding="utf-8")
    request = ToolSearchRequest(
        name="lexicmap",
        script_dir=tmp_path,
        explicit=None,
        tools_dir=tools_dir,
        env_var="CGMLST_LEXICMAP",
    )
    platform = ToolPlatform(
        os_aliases=("linux",),
        arch_aliases=("amd64", "x86_64"),
        exe_suffix="",
    )

    resolved = resolve_tool(request, platform)

    assert resolved == linux_tool.resolve()


def test_resolve_tool_uses_explicit_path_first(tmp_path: Path) -> None:
    explicit = tmp_path / "custom-blastn"
    explicit.write_text("", encoding="utf-8")
    bundled = tmp_path / "blastn-linux-amd64"
    bundled.write_text("", encoding="utf-8")
    request = ToolSearchRequest(
        name="blastn",
        script_dir=tmp_path,
        explicit=explicit,
        tools_dir=None,
        env_var="CGMLST_BLASTN",
    )
    platform = ToolPlatform(
        os_aliases=("linux",),
        arch_aliases=("amd64",),
        exe_suffix="",
    )

    resolved = resolve_tool(request, platform)

    assert resolved == explicit.resolve()


def test_resolve_tool_finds_nested_generic_binary(tmp_path: Path) -> None:
    nested = tmp_path / "tools" / "ncbi" / "bin"
    nested.mkdir(parents=True)
    blastn = nested / "blastn"
    blastn.write_text("", encoding="utf-8")
    request = ToolSearchRequest(
        name="blastn",
        script_dir=tmp_path,
        explicit=None,
        tools_dir=tmp_path / "tools",
        env_var="CGMLST_BLASTN",
    )
    platform = ToolPlatform(
        os_aliases=("linux",),
        arch_aliases=("amd64",),
        exe_suffix="",
    )

    resolved = resolve_tool(request, platform)

    assert resolved == blastn.resolve()


def test_resolve_tool_does_not_pick_bare_linux_binary_on_windows(tmp_path: Path) -> None:
    linux_binary = tmp_path / "lexicmap"
    linux_binary.write_text("", encoding="utf-8")
    request = ToolSearchRequest(
        name="lexicmap",
        script_dir=tmp_path,
        explicit=None,
        tools_dir=None,
        env_var="CGMLST_LEXICMAP",
    )
    platform = ToolPlatform(
        os_aliases=("windows", "win"),
        arch_aliases=("amd64",),
        exe_suffix=".exe",
    )

    resolved = resolve_tool(request, platform)

    assert resolved is None
