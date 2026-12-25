"""Stage 2 (5.2): the production compose file keeps its container hardening.

Reads docker-compose.prod.yml (no Docker needed).  The flags were checked against running
containers once (see docs/product-audit/09-change-log.md); this keeps them from being dropped
by a later edit.
"""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]

NO_NEW_PRIVILEGES = "no-new-privileges:true"
# Services whose container cannot gain privileges. `clamav` is left out on purpose: its image
# was not checked under these flags.
ALL_BUT_CLAMAV = ["db", "migrate", "api", "worker", "web", "proxy"]
# Services that also drop every capability and run with a read-only root filesystem.
LOCKED_DOWN = ["db", "migrate", "api", "worker"]


@pytest.mark.parametrize("name", ALL_BUT_CLAMAV)
def test_no_new_privileges(name: str) -> None:
    assert NO_NEW_PRIVILEGES in SERVICES[name].get("security_opt", [])


@pytest.mark.parametrize("name", LOCKED_DOWN)
def test_capabilities_are_dropped_and_the_root_filesystem_is_read_only(name: str) -> None:
    service = SERVICES[name]
    assert service.get("cap_drop") == ["ALL"]
    assert service.get("read_only") is True
    assert any(str(t).split(":")[0] == "/tmp" for t in service.get("tmpfs", [])), "needs a /tmp"


def test_only_the_capabilities_the_entrypoint_needs_are_added_back() -> None:
    assert set(SERVICES["api"]["cap_add"]) == {
        "CHOWN",
        "DAC_OVERRIDE",
        "FOWNER",
        "SETUID",
        "SETGID",
    }
    assert set(SERVICES["worker"]["cap_add"]) == {
        "CHOWN",
        "DAC_OVERRIDE",
        "FOWNER",
        "SETUID",
        "SETGID",
    }
    assert set(SERVICES["migrate"]["cap_add"]) == {"SETUID", "SETGID"}


@pytest.mark.parametrize("name", ["api", "worker", "migrate"])
def test_the_app_process_is_started_with_exec_so_it_is_pid_1(name: str) -> None:
    """`sh -c "... && su app -c ..."` leaves a shell as PID 1, and SIGTERM (docker stop) may not
    reach uvicorn. `exec setpriv` replaces each wrapper with the next process."""
    command = " ".join(SERVICES[name]["command"])
    assert "exec setpriv" in command or command.lstrip().startswith("setpriv")
    assert "su app" not in command


def test_the_image_default_command_also_uses_exec() -> None:
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    cmd = dockerfile[dockerfile.index("CMD ") :]
    assert "exec setpriv" in cmd and "su app" not in cmd and "exec uvicorn" in cmd
