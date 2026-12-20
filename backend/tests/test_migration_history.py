"""The migration history stays linear: one head, no orphaned or duplicate revisions.

Two branches that both descend from the same revision make ``alembic upgrade head`` fail
("multiple heads") only at deploy time. Catch it when the second branch is merged.
"""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parents[1]


def _script() -> ScriptDirectory:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    return ScriptDirectory.from_config(config)


def test_migrations_have_a_single_head() -> None:
    heads = _script().get_heads()
    assert len(heads) == 1, f"multiple migration heads, merge them: {heads}"


def test_every_revision_is_reachable_from_the_head() -> None:
    script = _script()
    reachable = {rev.revision for rev in script.walk_revisions()}
    on_disk = {
        path.stem.split("_", 1)[0] for path in (BACKEND / "alembic" / "versions").glob("*.py")
    }
    assert on_disk <= reachable, f"revisions not in the chain: {sorted(on_disk - reachable)}"
