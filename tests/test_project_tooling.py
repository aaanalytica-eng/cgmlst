from __future__ import annotations

import tomllib
from pathlib import Path


ROOT = Path(__file__).parents[1]


def _requirement_name(requirement: str) -> str:
    for separator in ("==", ">=", "<=", "~=", "!=", ">", "<"):
        if separator in requirement:
            return requirement.split(separator, maxsplit=1)[0].casefold()
    return requirement.casefold()


def test_python_tooling_contract_is_declared() -> None:
    # Given: Todo 2 requires a reproducible Python tooling contract.
    pyproject_path = ROOT / "pyproject.toml"
    requirements_path = ROOT / "requirements-colab.txt"

    # When: the project metadata and Colab export are loaded.
    pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    requirements = requirements_path.read_text(encoding="utf-8").splitlines()

    # Then: runtime, test markers and strict new-package gates are explicit.
    runtime_dependencies = pyproject["project"]["dependencies"]
    dependency_names = {_requirement_name(requirement) for requirement in runtime_dependencies}
    assert {
        "biopython",
        "lmdb",
        "parasail",
        "requests",
        "beautifulsoup4",
        "tqdm",
        "urllib3",
        "lxml",
    } <= dependency_names

    dev_dependencies = {
        _requirement_name(requirement) for requirement in pyproject["dependency-groups"]["dev"]
    }
    assert {"pytest", "ruff", "basedpyright"} <= dev_dependencies

    markers = pyproject["tool"]["pytest"]["ini_options"]["markers"]
    assert "e2e: marks tests that require end-to-end pipeline surfaces." in markers
    assert "benchmark: marks scientific concordance or performance benchmark tests." in markers
    assert "tool_required: marks tests that require external binaries or native tools." in markers

    basedpyright_config = pyproject["tool"]["basedpyright"]
    assert basedpyright_config["include"] == ["cgmlst"]
    assert basedpyright_config["typeCheckingMode"] == "all"
    assert "reportMissingReturnType" not in basedpyright_config
    assert pyproject["tool"]["ruff"]["src"] == ["cgmlst", "tests"]
    assert pyproject["tool"]["ruff"]["lint"]["select"] == ["ALL"]

    pinned_runtime = [line for line in requirements if line and not line.startswith("#")]
    pinned_runtime_names = {_requirement_name(requirement) for requirement in pinned_runtime}
    assert dependency_names <= pinned_runtime_names
    assert all("==" in requirement for requirement in pinned_runtime)
    assert "pytest" not in pinned_runtime_names
    assert "ruff" not in pinned_runtime_names
    assert "basedpyright" not in pinned_runtime_names
