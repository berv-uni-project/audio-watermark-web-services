"""Compose file checks for the Local_Stack and CI stack.

The files are parsed as YAML, so the tests run without Docker. Compose variables stay
unexpanded in the parsed values.

**Validates: Requirements 2.10, 18.6, 18.10, 18.12, 18.20**
"""

from pathlib import Path

import pytest
import yaml

BACKEND = Path(__file__).resolve().parents[1]
APP_SERVICES = ("api", "worker", "migrate")
BUILD_CACHE_KEYS = {"cache_from", "cache_to"}


def _load(name: str) -> dict:
    data = yaml.safe_load((BACKEND / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


@pytest.fixture(scope="module")
def base() -> dict:
    return _load("docker-compose.yml")


@pytest.fixture(scope="module", params=["docker-compose.override.yml", "docker-compose.ci.yml"])
def extra(request) -> dict:
    return _load(request.param)


@pytest.fixture(
    scope="module",
    params=["docker-compose.yml", "docker-compose.override.yml", "docker-compose.ci.yml"],
)
def any_file(request) -> dict:
    return _load(request.param)


def test_no_version_or_links_keys(any_file: dict) -> None:
    assert "version" not in any_file
    for service in any_file["services"].values():
        assert "links" not in service


def test_emulator_port_published_on_loopback_only(base: dict, extra: dict) -> None:
    ports = base["services"]["emulator"]["ports"]
    assert ports
    for port in ports:
        assert isinstance(port, str)
        assert port.startswith("127.0.0.1:")
    # Neither extra file may publish emulator ports on another address.
    assert "ports" not in extra["services"].get("emulator", {})


def test_published_api_port_is_loopback(base: dict) -> None:
    for port in base["services"]["api"]["ports"]:
        assert port.startswith("127.0.0.1:")


def test_emulator_telemetry_off(base: dict, extra: dict) -> None:
    assert base["services"]["emulator"]["environment"]["EMULATOR_TELEMETRY"] == "off"
    for service in extra["services"].values():
        env = service.get("environment") or {}
        assert env.get("EMULATOR_TELEMETRY", "off") == "off"


@pytest.mark.parametrize("service", ["api", "worker"])
def test_app_services_blocked_unless_init_and_migrate_succeed(base: dict, service: str) -> None:
    depends = base["services"][service]["depends_on"]
    for dependency in ("init", "migrate"):
        assert depends[dependency]["condition"] == "service_completed_successfully"


def test_init_and_migrate_are_not_restarted(base: dict) -> None:
    # A restart policy would hide a failed Init_Service or migration.
    for name in ("init", "migrate"):
        assert base["services"][name]["restart"] == "no"


def test_extra_files_keep_dependencies_and_init(extra: dict) -> None:
    for name, service in extra["services"].items():
        depends = service.get("depends_on") or {}
        for dependency, spec in depends.items() if isinstance(depends, dict) else []:
            if dependency in ("init", "migrate"):
                assert spec["condition"] == "service_completed_successfully", name
        assert "profiles" not in service, name
    assert "init" not in extra["services"] or set(extra["services"]["init"]) <= {"environment"}


def test_extra_files_do_not_change_images_or_builds(extra: dict) -> None:
    for name in APP_SERVICES:
        service = extra["services"].get(name, {})
        assert "image" not in service, name
        build = service.get("build")
        if build is not None:
            assert isinstance(build, dict), name
            assert set(build) <= BUILD_CACHE_KEYS, name


def test_api_and_migrate_share_image_and_build(base: dict) -> None:
    api = base["services"]["api"]
    migrate = base["services"]["migrate"]
    assert api["image"] == migrate["image"]
    assert api["build"] == migrate["build"]
    assert api["build"]["dockerfile"] == "Dockerfile.api"
    assert base["services"]["worker"]["image"] != api["image"]
    assert base["services"]["worker"]["build"]["dockerfile"] == "Dockerfile.worker"
