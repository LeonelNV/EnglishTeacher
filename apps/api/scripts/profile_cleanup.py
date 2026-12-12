"""Cleans the learning profile of benchmark and test calls.

Since phase 5c, benchmarks (`voice_bench`, `ws_conversation`) and browser tests (`?test`)
mark their calls as tests, and those never change the profile. Calls recorded before
that count as real ones; this script marks them and recomputes the scores.

    uv run python -m scripts.profile_cleanup list
    uv run python -m scripts.profile_cleanup mark-test 0f1e2d3c 4b5a6978 ...
    uv run python -m scripts.profile_cleanup mark-test --except a1b2c3d4 9c8d7e6f
    uv run python -m scripts.profile_cleanup mark-real e5f6a7b8
    uv run python -m scripts.profile_cleanup rebuild

Ids can be shortened to any unique prefix. Before writing, the database file is
copied next to it (`tutor.db.bak-<time>`). Nothing is deleted: test calls keep their
turns, corrections and latency, and still show up in the metrics view.
"""

import argparse
import shutil
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, func
from sqlmodel import Session as DBSession
from sqlmodel import col, select

from app.config import Settings
from app.db import Store, make_engine
from app.models import FluencyRecord, SkillObservation, Turn

USER_ID = "local"
PREVIEW_CHARS = 48


def _counts(engine: Engine, model: type[FluencyRecord] | type[SkillObservation]) -> dict[str, int]:
    with DBSession(engine) as db:
        rows = db.exec(select(model.session_id, func.count()).group_by(model.session_id))
        return {sid: n for sid, n in rows}


def _first_words(engine: Engine) -> dict[str, str]:
    """The learner's first answer in each call, to recognize it."""
    with DBSession(engine) as db:
        rows = db.exec(
            select(Turn.session_id, Turn.text)
            .where(Turn.role == "user")
            .order_by(col(Turn.session_id), col(Turn.idx))
        )
        first: dict[str, str] = {}
        for sid, text in rows:
            first.setdefault(sid, text)
        return first


def list_sessions(store: Store, engine: Engine) -> None:
    fluency = _counts(engine, FluencyRecord)
    observations = _counts(engine, SkillObservation)
    words = _first_words(engine)
    header = f"{'id':8}  {'started (UTC)':16}  {'kind':4}  {'ans':>3}  {'obs':>3}"
    print(f"{header}  topic / first answer")
    for s in store.sessions(USER_ID):
        preview = words.get(s.id, "")[:PREVIEW_CHARS]
        label = s.topic or "—"
        print(
            f"{s.id[:8]}  {s.started_at:%Y-%m-%d %H:%M}  {'test' if s.is_test else 'real'}  "
            f"{fluency.get(s.id, 0):>3}  {observations.get(s.id, 0):>3}  {label} · {preview}"
        )
    print("\nans: analyzed spoken answers · obs: skill observations (what moves the scores)")


def resolve(store: Store, prefixes: Sequence[str]) -> list[str]:
    """Full ids for the given prefixes; raises ValueError on unknown or ambiguous ones."""
    ids = [s.id for s in store.sessions(USER_ID)]
    resolved = []
    for prefix in prefixes:
        matches = [i for i in ids if i.startswith(prefix)]
        if len(matches) != 1:
            problem = "no call" if not matches else f"{len(matches)} calls"
            raise ValueError(f"'{prefix}' matches {problem}")
        resolved.append(matches[0])
    return resolved


def backup(database_url: str) -> Path | None:
    path = Path(database_url.split("///", 1)[-1])
    if not database_url.startswith("sqlite") or not path.is_file():
        return None
    copy = path.with_name(f"{path.name}.bak-{datetime.now(UTC):%Y%m%d-%H%M%S}")
    shutil.copy2(path, copy)
    return copy


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="every call, real or test, with what it analyzed")
    mark = sub.add_parser("mark-test", help="mark calls as tests, then rebuild the scores")
    mark.add_argument("ids", nargs="*", help="call ids or unique prefixes")
    mark.add_argument("--except", dest="keep", nargs="+", metavar="ID", help="mark all but these")
    real = sub.add_parser("mark-real", help="mark calls as real again, then rebuild")
    real.add_argument("ids", nargs="+")
    sub.add_parser("rebuild", help="recompute the scores from the real calls")
    args = parser.parse_args()

    settings = Settings()
    engine = make_engine(settings.database_url)
    store = Store(engine)
    if args.command == "list":
        list_sessions(store, engine)
        return 0

    try:
        if args.command == "mark-test":
            if bool(args.ids) == bool(args.keep):
                print("give either call ids or --except ids", file=sys.stderr)
                return 2
            if args.keep:
                keep = set(resolve(store, args.keep))
                ids = [s.id for s in store.sessions(USER_ID) if s.id not in keep]
            else:
                ids = resolve(store, args.ids)
        elif args.command == "mark-real":
            ids = resolve(store, args.ids)
        else:
            ids = []
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2

    copy = backup(settings.database_url)
    if copy is not None:
        print(f"backup: {copy}")
    if args.command != "rebuild":
        changed = store.set_test_sessions(ids, is_test=args.command == "mark-test")
        print(f"{changed} call(s) marked as {'test' if args.command == 'mark-test' else 'real'}")
    skills = store.rebuild_profile(USER_ID, settings.skill_alpha)
    print(f"profile rebuilt from the real calls: {skills} skill(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
