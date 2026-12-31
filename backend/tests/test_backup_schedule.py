"""Stage 2 (5.2, IN5): the scheduled backup entry point and its freshness check.

Runs the real `scripts/backup_all.sh` and `scripts/backup_check.sh` with stub backup scripts
standing in for `db_backup.sh` and `attachments_backup.sh`, so no database or Docker is used.
"""

import shutil
import subprocess
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")


def _stub(path: Path, *, exit_code: int, marker: Path) -> Path:
    path.write_text(f'#!/usr/bin/env bash\necho ran > "{marker.as_posix()}"\nexit {exit_code}\n')
    path.chmod(0o755)  # run directly, like the real scripts
    return path


def _run(script: str, tmp_path: Path, *args: str, **env: str):
    full_env = {"PATH": "/usr/bin:/bin:/mingw64/bin", "BACKUP_DIR": (tmp_path / "b").as_posix()}
    full_env.update(env)
    return subprocess.run(
        [BASH, (SCRIPTS / script).as_posix(), *args],
        capture_output=True,
        text=True,
        env=full_env,
        timeout=60,
    )


def _wrapper(tmp_path: Path, db: int, files: int, **env: str):
    db_ran, files_ran = tmp_path / "db.ran", tmp_path / "files.ran"
    result = _run(
        "backup_all.sh",
        tmp_path,
        BACKUP_DB_SCRIPT=_stub(tmp_path / "db.sh", exit_code=db, marker=db_ran).as_posix(),
        BACKUP_FILES_SCRIPT=_stub(tmp_path / "f.sh", exit_code=files, marker=files_ran).as_posix(),
        **env,
    )
    return result, db_ran.exists(), files_ran.exists(), tmp_path / "b" / ".last_success"


def test_a_good_run_records_when_it_finished(tmp_path: Path) -> None:
    result, db_ran, files_ran, stamp = _wrapper(tmp_path, 0, 0)
    assert result.returncode == 0, result.stderr
    assert db_ran and files_ran
    assert abs(int(stamp.read_text().split()[0]) - time.time()) < 120


def test_a_failed_database_backup_fails_the_run_but_files_are_still_backed_up(
    tmp_path: Path,
) -> None:
    result, db_ran, files_ran, stamp = _wrapper(tmp_path, 1, 0)
    assert result.returncode != 0
    assert db_ran and files_ran  # one failure does not skip the other
    assert not stamp.exists()


def test_a_failed_files_backup_fails_the_run(tmp_path: Path) -> None:
    result, _, _, stamp = _wrapper(tmp_path, 0, 1)
    assert result.returncode != 0
    assert not stamp.exists()


def test_a_failed_run_leaves_the_earlier_success_time_alone(tmp_path: Path) -> None:
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / ".last_success").write_text("1000 earlier\n")
    _wrapper(tmp_path, 1, 0)
    assert (tmp_path / "b" / ".last_success").read_text().startswith("1000")


def test_attachments_can_be_skipped_when_they_live_in_s3(tmp_path: Path) -> None:
    result, db_ran, files_ran, stamp = _wrapper(tmp_path, 0, 1, BACKUP_SKIP_ATTACHMENTS="true")
    assert result.returncode == 0, result.stderr
    assert db_ran and not files_ran
    assert stamp.exists()


def _stamp(tmp_path: Path, age_hours: float | None) -> None:
    (tmp_path / "b").mkdir(exist_ok=True)
    if age_hours is not None:
        when = int(time.time() - age_hours * 3600)
        (tmp_path / "b" / ".last_success").write_text(f"{when} x\n")


def test_check_passes_for_a_recent_backup(tmp_path: Path) -> None:
    _stamp(tmp_path, 3)
    result = _run("backup_check.sh", tmp_path)
    assert result.returncode == 0, result.stderr


def test_check_fails_for_a_stale_backup_and_says_how_old(tmp_path: Path) -> None:
    _stamp(tmp_path, 40)
    result = _run("backup_check.sh", tmp_path)
    assert result.returncode == 1
    assert "STALE" in result.stderr and "40" in result.stderr


def test_check_fails_differently_when_no_backup_ever_succeeded(tmp_path: Path) -> None:
    _stamp(tmp_path, None)
    result = _run("backup_check.sh", tmp_path)
    assert result.returncode == 2
    assert "never" in result.stderr.lower()


def test_check_threshold_is_an_argument(tmp_path: Path) -> None:
    _stamp(tmp_path, 3)
    assert _run("backup_check.sh", tmp_path, "2").returncode == 1
    assert _run("backup_check.sh", tmp_path, "4").returncode == 0
