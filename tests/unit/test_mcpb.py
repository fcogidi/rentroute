from __future__ import annotations

import configparser
import importlib.metadata
import json
import struct
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import rentroute

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "mcpb"
PROVIDER_GROUPS = ("rentroute.sources", "rentroute.geocoders", "rentroute.routers")


def _manifest() -> dict:
    return json.loads((TEMPLATE / "manifest.json").read_text(encoding="utf-8"))


def _root_entry_points() -> dict:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return {group: project["entry-points"][group] for group in PROVIDER_GROUPS}


def test_mcpb_manifest_and_runtime_metadata_match_package() -> None:
    manifest = _manifest()
    assert manifest["manifest_version"] == "0.4"
    assert manifest["name"] == "rentroute"
    assert manifest["version"] == rentroute.__version__

    server = manifest["server"]
    assert server["type"] == "uv"
    assert (TEMPLATE / server["entry_point"]).is_file()
    config = server["mcp_config"]
    assert config["command"] == "uv"
    assert config["args"] == ["run", "--directory", "${__dirname}", "server.py"]
    assert config["env"] == {
        "REALTYAPI_KEY": "${user_config.realtyapi_key}",
        "RENTROUTE_CONTACT": "${user_config.rentroute_contact}",
    }

    tools = {tool["name"] for tool in manifest["tools"]}
    assert tools == {"search_rentals", "plan_commute", "list_providers"}
    assert manifest["user_config"]["realtyapi_key"]["sensitive"] is True
    assert manifest["user_config"]["realtyapi_key"]["required"] is False
    assert manifest["privacy_policies"] == ["https://fcogidi.github.io/rentroute/services/"]

    project = tomllib.loads((TEMPLATE / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["version"] == rentroute.__version__
    assert project["project"]["requires-python"] == ">=3.12"
    assert project["project"]["dependencies"] == ["mcp>=2,<3"]
    assert "build-system" not in project

    icon = (TEMPLATE / "icon.png").read_bytes()
    assert icon[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", icon[16:24]) == (512, 512)
    assert icon[24] == 8
    assert icon[25] == 6


def test_build_mcpb_creates_self_contained_uv_bundle(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "scripts/build_mcpb.py", "--output-dir", str(tmp_path)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    assert str(tmp_path) in result.stdout
    bundle = tmp_path / f"rentroute-{rentroute.__version__}.mcpb"
    assert bundle.is_file()

    with zipfile.ZipFile(bundle) as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["version"] == rentroute.__version__
        assert manifest["server"]["type"] == "uv"
        assert "manifest.json" in names
        assert "pyproject.toml" in names
        assert "server.py" in names
        assert "icon.png" in names
        assert "src/rentroute/mcp_server.py" in names
        assert "src/rentroute/schemas/result-v1.json" in names
        dist_info = f"src/rentroute-{rentroute.__version__}.dist-info"
        assert f"{dist_info}/METADATA" in names
        assert f"{dist_info}/entry_points.txt" in names
        entry_points = configparser.ConfigParser()
        entry_points.read_string(archive.read(f"{dist_info}/entry_points.txt").decode())
        expected = _root_entry_points()
        for group in PROVIDER_GROUPS:
            assert dict(entry_points[group]) == expected[group]
        assert not any("__pycache__" in name or name.endswith((".pyc", ".pyo")) for name in names)

    stage_src = ROOT / "build" / "mcpb" / "src"
    distributions = [
        distribution
        for distribution in importlib.metadata.distributions(path=[str(stage_src)])
        if distribution.metadata["Name"] == "rentroute"
    ]
    assert len(distributions) == 1
    installed = {(entry.group, entry.name): entry.value for entry in distributions[0].entry_points}
    for group, entries in _root_entry_points().items():
        for name, value in entries.items():
            assert installed[(group, name)] == value
