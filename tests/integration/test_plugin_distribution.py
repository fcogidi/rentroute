from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _plugin_module() -> str:
    return """from rentroute.api import (
    Address, Commute, GeoPoint, Listing, Money, ProviderMetadata,
    ProviderContext, RentPeriod, SearchQuery, PROVIDER_API_VERSION,
)

class TestSource:
    metadata = ProviderMetadata(
        name="testsource",
        api_version=PROVIDER_API_VERSION,
        description="external test source",
    )
    def __init__(self, context: ProviderContext, **options: object) -> None:
        self.context = context
    def fetch(self, query: SearchQuery) -> list[Listing]:
        return [Listing(
            id="external-1",
            source="testsource",
            url="https://example.invalid/1",
            address=Address(display="External Street 1", city="Testville"),
            lat=43.65,
            lon=-79.38,
            rent=Money(1000, "CAD", RentPeriod.MONTH),
            bedrooms=1,
            area_sqm=50,
        )]

class TestGeocoder:
    metadata = ProviderMetadata(
        name="testgeocoder",
        api_version=PROVIDER_API_VERSION,
        description="external test geocoder",
    )
    def __init__(self, context: ProviderContext, **options: object) -> None:
        pass
    def geocode(self, text: str) -> GeoPoint:
        return GeoPoint(text, 43.64, -79.38)

class TestRouter:
    metadata = ProviderMetadata(
        name="testrouter",
        api_version=PROVIDER_API_VERSION,
        description="external test router",
    )
    def __init__(self, context: ProviderContext, **options: object) -> None:
        pass
    def plan(self, origin, destination, depart=None) -> Commute:
        return Commute(900, 0, ())
"""


def _build_plugin_wheel(directory: Path) -> Path:
    wheel = directory / "rentroute_test_provider-0.1.0-py3-none-any.whl"
    dist_info = "rentroute_test_provider-0.1.0.dist-info"
    files = {
        "rentroute_test_provider/__init__.py": _plugin_module(),
        f"{dist_info}/METADATA": (
            "Metadata-Version: 2.1\n"
            "Name: rentroute-test-provider\n"
            "Version: 0.1.0\n"
            "Requires-Python: >=3.12\n"
        ),
        f"{dist_info}/WHEEL": (
            "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        ),
        f"{dist_info}/entry_points.txt": (
            "[rentroute.sources]\ntestsource = rentroute_test_provider:TestSource\n\n"
            "[rentroute.geocoders]\ntestgeocoder = rentroute_test_provider:TestGeocoder\n\n"
            "[rentroute.routers]\ntestrouter = rentroute_test_provider:TestRouter\n"
        ),
    }
    record_lines = []
    for name in files:
        record_lines.append(f"{name},,")
    record_lines.append(f"{dist_info}/RECORD,,")
    files[f"{dist_info}/RECORD"] = "\n".join(record_lines) + "\n"
    with zipfile.ZipFile(wheel, "w") as archive:
        for name in files:
            archive.writestr(name, files[name])
    return wheel


@pytest.mark.integration
def test_wheel_install_and_external_entry_point_provider() -> None:
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        dist = work / "dist"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "build",
                "--wheel",
                "--no-isolation",
                "--outdir",
                str(dist),
            ],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        project_wheel = next(dist.glob("rentroute-*.whl"))
        assert project_wheel.is_file()
        with zipfile.ZipFile(project_wheel) as archive:
            names = archive.namelist()
            assert "rentroute/schemas/result-v1.json" in names
            assert "rentroute/schemas/providers-v1.json" in names
            assert not any(name.startswith("commute_hunter") for name in names)

        plugin_wheel = _build_plugin_wheel(work)
        venv = work / "venv"
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        python = venv / "bin" / "python"
        if os.name == "nt":
            python = venv / "Scripts" / "python.exe"
        subprocess.run(
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--no-index",
                "--no-deps",
                str(project_wheel),
                str(plugin_wheel),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

        env = {"PATH": os.environ.get("PATH", ""), "PYTHONNOUSERSITE": "1"}
        completed = subprocess.run(
            [
                str(python),
                "-m",
                "rentroute",
                "search",
                "--source",
                "testsource",
                "--geocoder",
                "testgeocoder",
                "--router",
                "testrouter",
                "--location",
                "Testville",
                "--destination",
                "Work",
                "--cache-dir",
                str(work / "cache"),
                "--json",
                "-",
                "--quiet",
            ],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        payload = __import__("json").loads(completed.stdout)
        assert payload["status"] == "ok"
        assert payload["ranked"][0]["listing"]["source"] == "testsource"
        assert payload["ranked"][0]["score_seconds"] == 900.0

        providers = subprocess.run(
            [str(python), "-m", "rentroute", "providers"],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        assert "testsource" in providers.stdout
        help_result = subprocess.run(
            [str(python), "-m", "rentroute", "--help"],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        assert "testsource" in help_result.stdout
