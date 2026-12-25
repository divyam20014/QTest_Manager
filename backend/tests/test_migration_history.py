"""The migration history stays linear: one head, no orphaned or duplicate revisions.

Two branches that both descend from the same revision make ``alembic upgrade head`` fail
("multiple heads") only at deploy time. Catch it when the second branch is merged.
"""

import re
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parents[1]


def _script() -> ScriptDirectory:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    return ScriptDirectory.from_config(config)


def _revision_ids(folder: Path) -> set[str]:
    """The revision id each migration file declares, read from the file, not its name:
    files are named `<rev>_<slug>` (older) or `<date>_<rev>_<slug>` (alembic.ini's template)."""
    found = set()
    for path in folder.glob("*.py"):
        match = re.search(
            r"^revision\s*(?::[^=]+)?=\s*[\"']([0-9a-z]+)[\"']", path.read_text("utf-8"), re.M
        )
        assert match, f"{path.name} declares no revision"
        found.add(match.group(1))
    return found


def test_revision_ids_are_read_from_the_file_whatever_the_file_is_called(tmp_path: Path) -> None:
    (tmp_path / "abc123_old_style.py").write_text('revision = "abc123"\n', "utf-8")
    (tmp_path / "20261224_def456_new_style.py").write_text(
        'revision: str = "def456"\ndown_revision = "abc123"\n', "utf-8"
    )
    assert _revision_ids(tmp_path) == {"abc123", "def456"}


def test_migrations_have_a_single_head() -> None:
    heads = _script().get_heads()
    assert len(heads) == 1, f"multiple migration heads, merge them: {heads}"


def test_every_revision_is_reachable_from_the_head() -> None:
    script = _script()
    reachable = {rev.revision for rev in script.walk_revisions()}
    on_disk = _revision_ids(BACKEND / "alembic" / "versions")
    assert on_disk <= reachable, f"revisions not in the chain: {sorted(on_disk - reachable)}"
