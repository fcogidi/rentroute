#!/usr/bin/env python3
"""Build the RentRoute Claude Desktop MCPB bundle."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = ROOT / "mcpb"
SOURCE_PACKAGE = ROOT / "src" / "rentroute"


def _read_version() -> str:
    init_text = (ROOT / "src" / "rentroute" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__ = "([^"]+)"', init_text, re.MULTILINE)
    if not match:
        raise SystemExit("Could not read rentroute.__version__")
    version = match.group(1)
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    if pyproject["project"]["version"] != version:
        raise SystemExit("Version mismatch between pyproject.toml and src/rentroute/__init__.py")
    return version


def _check_template_versions(version: str) -> None:
    manifest = json.loads((TEMPLATE_DIR / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != version:
        raise SystemExit(
            f"mcpb/manifest.json version {manifest.get('version')!r} does not match {version!r}"
        )
    pyproject = tomllib.loads((TEMPLATE_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    if pyproject["project"]["version"] != version:
        raise SystemExit(
            "mcpb/pyproject.toml version "
            f"{pyproject['project']['version']!r} does not match {version!r}"
        )


def _copy_package(destination: Path) -> None:
    shutil.copytree(
        SOURCE_PACKAGE,
        destination,
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            "*.pyo",
            ".DS_Store",
        ),
    )


def _write_dist_info(stage: Path, version: str) -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    dist_info = stage / "src" / f"rentroute-{version}.dist-info"
    dist_info.mkdir(parents=True)
    metadata = [
        "Metadata-Version: 2.1",
        "Name: rentroute",
        f"Version: {version}",
        f"Summary: {project['description']}",
        f"Requires-Python: {project['requires-python']}",
        "",
    ]
    (dist_info / "METADATA").write_text("\n".join(metadata), encoding="utf-8")

    sections: list[str] = []
    scripts = project.get("scripts", {})
    if scripts:
        sections.append("[console_scripts]")
        sections.extend(f"{name} = {value}" for name, value in sorted(scripts.items()))
        sections.append("")
    for group, entries in sorted(project.get("entry-points", {}).items()):
        sections.append(f"[{group}]")
        sections.extend(f"{name} = {value}" for name, value in sorted(entries.items()))
        sections.append("")
    (dist_info / "entry_points.txt").write_text("\n".join(sections), encoding="utf-8")
    (dist_info / "INSTALLER").write_text("mcpb\n", encoding="utf-8")


def build_bundle(output_dir: Path) -> Path:
    version = _read_version()
    _check_template_versions(version)

    stage = ROOT / "build" / "mcpb"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    for name in (
        "manifest.json",
        "pyproject.toml",
        "server.py",
        "icon.png",
        ".mcpbignore",
    ):
        shutil.copy2(TEMPLATE_DIR / name, stage / name)
    _copy_package(stage / "src" / "rentroute")
    _write_dist_info(stage, version)

    manifest = json.loads((stage / "manifest.json").read_text(encoding="utf-8"))
    entry_point = manifest["server"]["entry_point"]
    if not (stage / entry_point).is_file():
        raise SystemExit(f"Manifest entry point not found: {entry_point}")

    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"rentroute-{version}.mcpb"
    files = sorted(path for path in stage.rglob("*") if path.is_file())
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            info = zipfile.ZipInfo(
                path.relative_to(stage).as_posix(),
                date_time=(2020, 1, 1, 0, 0, 0),
            )
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, path.read_bytes())
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "dist",
        help="directory for the generated .mcpb (default: dist)",
    )
    args = parser.parse_args(argv)
    output = build_bundle(args.output_dir)
    print(f"Built {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
