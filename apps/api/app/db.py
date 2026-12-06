"""Engine setup and a small repository. Calls are synchronous (SQLite, a few ms)."""

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, func
from sqlmodel import Session as DBSession
from sqlmodel import SQLModel, create_engine, select

from app.models import LLMCall, Session, Turn, TurnMetrics


def make_engine(database_url: str) -> Engine:
    connect_args: dict[str, object] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        path = database_url.split("///", 1)[-1]
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(database_url, connect_args=connect_args)
    SQLModel.metadata.create_all(engine)
    return engine


class Store:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def _db(self) -> DBSession:
        # Objects stay readable after commit (they are logged and passed around).
        return DBSession(self._engine, expire_on_commit=False)

    def create_session(self, session_id: str, topic: str | None) -> None:
        with self._db() as db:
            db.add(Session(id=session_id, topic=topic))
            db.commit()

    def end_session(self, session_id: str) -> None:
        with self._db() as db:
            row = db.get(Session, session_id)
            if row and row.ended_at is None:
                row.ended_at = datetime.now(UTC)
                db.commit()

    def add_turn(self, session_id: str, idx: int, role: str, text: str) -> int:
        with self._db() as db:
            turn = Turn(session_id=session_id, idx=idx, role=role, text=text)
            db.add(turn)
            db.commit()
            assert turn.id is not None
            return turn.id

    def add_turn_metrics(self, metrics: TurnMetrics) -> None:
        with self._db() as db:
            db.add(metrics)
            db.commit()

    def add_llm_call(self, call: LLMCall) -> None:
        with self._db() as db:
            db.add(call)
            db.commit()

    def total_llm_cost(self) -> float:
        with self._db() as db:
            total = db.exec(select(func.coalesce(func.sum(LLMCall.cost_usd), 0.0))).one()
            return float(total)

    def turns(self, session_id: str) -> list[Turn]:
        with self._db() as db:
            return list(db.exec(select(Turn).where(Turn.session_id == session_id).order_by("idx")))
