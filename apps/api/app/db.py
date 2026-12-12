"""Engine setup and a small repository. Calls are synchronous (SQLite, a few ms)."""

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, func, inspect, text
from sqlmodel import Session as DBSession
from sqlmodel import SQLModel, col, create_engine, select

from app.models import (
    ErrorRecord,
    FluencyRecord,
    LLMCall,
    Session,
    SkillObservation,
    SkillState,
    Turn,
    TurnMetrics,
)
from app.services.scoring import INITIAL_SCORE, update_score


def make_engine(database_url: str) -> Engine:
    connect_args: dict[str, object] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        path = database_url.split("///", 1)[-1]
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(database_url, connect_args=connect_args)
    SQLModel.metadata.create_all(engine)
    _add_missing_columns(engine)
    return engine


def _add_missing_columns(engine: Engine) -> None:
    """Minimal forward migration: adds new nullable/defaulted columns to existing tables.

    `create_all` only creates missing tables. Until the schema needs real migrations
    (renames, type changes), this keeps an existing database usable after an upgrade.
    """
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                ddl_type = column.type.compile(dialect=engine.dialect)
                default = ""
                if column.default is not None and column.default.is_scalar:
                    value = getattr(column.default, "arg", None)
                    default = f" DEFAULT {int(value) if isinstance(value, bool) else value!r}"
                conn.execute(
                    text(
                        f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {ddl_type}{default}'
                    )
                )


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

    def update_turn(self, turn_id: int, text: str, *, interrupted: bool) -> None:
        with self._db() as db:
            turn = db.get(Turn, turn_id)
            if turn is not None:
                turn.text = text
                turn.interrupted = interrupted
                db.commit()

    def add_turn_metrics(self, metrics: TurnMetrics) -> None:
        with self._db() as db:
            db.add(metrics)
            db.commit()

    def set_client_latency(self, turn_id: int, ms: float) -> None:
        with self._db() as db:
            metrics = db.get(TurnMetrics, turn_id)
            if metrics is not None:
                metrics.client_end_to_audio_ms = ms
                db.commit()

    def turn_metrics(self, turn_id: int) -> TurnMetrics | None:
        with self._db() as db:
            return db.get(TurnMetrics, turn_id)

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

    # --- learning profile (phase 4) -------------------------------------------

    def save_analysis(
        self,
        *,
        user_id: str,
        session_id: str,
        turn_id: int,
        errors: list[ErrorRecord],
        well_used: Sequence[tuple[str, str]],
        fluency: FluencyRecord | None,
        alpha: float,
    ) -> None:
        """Stores one analyzed answer and updates the skill scores, in one transaction.
        `well_used`: (skill, area) pairs used correctly."""
        updates: list[tuple[str, str, bool, int | None]] = [
            (e.skill, e.area, False, e.severity) for e in errors
        ]
        updates += [(skill, area, True, None) for skill, area in well_used]
        with self._db() as db:
            for error in errors:
                db.add(error)
            states: dict[str, SkillState] = {}
            for skill, area, correct, severity in updates:
                state = states.get(skill) or db.get(SkillState, (user_id, skill))
                if state is None:
                    state = SkillState(user_id=user_id, skill=skill, area=area, score=INITIAL_SCORE)
                state.score = update_score(
                    state.score, correct=correct, severity=severity or 1, alpha=alpha
                )
                state.n_observations += 1
                state.updated_at = datetime.now(UTC)
                states[skill] = state
                db.add(state)
                db.add(
                    SkillObservation(
                        user_id=user_id,
                        session_id=session_id,
                        turn_id=turn_id,
                        skill=skill,
                        area=area,
                        correct=correct,
                        severity=severity,
                        score_after=state.score,
                    )
                )
            if fluency is not None:
                db.add(fluency)
            db.commit()

    def skill_states(self, user_id: str) -> list[SkillState]:
        with self._db() as db:
            return list(db.exec(select(SkillState).where(SkillState.user_id == user_id)))

    def session_errors(self, session_id: str) -> list[ErrorRecord]:
        with self._db() as db:
            query = select(ErrorRecord).where(ErrorRecord.session_id == session_id)
            return list(db.exec(query.order_by("id")))

    def session_observations(self, session_id: str) -> list[SkillObservation]:
        with self._db() as db:
            query = select(SkillObservation).where(SkillObservation.session_id == session_id)
            return list(db.exec(query.order_by("id")))

    def session_fluency(self, session_id: str) -> list[FluencyRecord]:
        with self._db() as db:
            query = select(FluencyRecord).where(FluencyRecord.session_id == session_id)
            return list(db.exec(query.order_by("turn_id")))

    def session_user(self, session_id: str) -> str:
        with self._db() as db:
            row = db.get(Session, session_id)
            return row.user_id if row else "local"

    # --- profile and metrics views (phase 5) ------------------------------------

    def skill_observations(self, user_id: str) -> list[SkillObservation]:
        with self._db() as db:
            query = select(SkillObservation).where(SkillObservation.user_id == user_id)
            return list(db.exec(query.order_by(col(SkillObservation.id))))

    def user_errors(self, user_id: str) -> list[ErrorRecord]:
        with self._db() as db:
            query = (
                select(ErrorRecord)
                .join(Session, col(Session.id) == col(ErrorRecord.session_id))
                .where(Session.user_id == user_id)
                .order_by(col(ErrorRecord.id))
            )
            return list(db.exec(query))

    def user_fluency(self, user_id: str) -> list[tuple[Session, FluencyRecord]]:
        """Fluency of every analyzed answer with its call, oldest first."""
        with self._db() as db:
            query = (
                select(Session, FluencyRecord)
                .join(FluencyRecord, col(FluencyRecord.session_id) == col(Session.id))
                .where(Session.user_id == user_id)
                .order_by(col(Session.started_at), col(FluencyRecord.turn_id))
            )
            return [(s, f) for s, f in db.exec(query)]

    def recent_sessions_with_metrics(self, user_id: str, limit: int | None) -> list[Session]:
        """The last `limit` calls (all when None) with at least one measured turn,
        newest first."""
        with self._db() as db:
            measured = (
                select(Turn.session_id)
                .join(TurnMetrics, col(TurnMetrics.turn_id) == col(Turn.id))
                .distinct()
            )
            query = (
                select(Session)
                .where(Session.user_id == user_id, col(Session.id).in_(measured))
                .order_by(col(Session.started_at).desc())
            )
            if limit is not None:
                query = query.limit(limit)
            return list(db.exec(query))

    def turn_metrics_of(self, session_ids: Sequence[str]) -> list[tuple[str, TurnMetrics]]:
        with self._db() as db:
            query = (
                select(Turn.session_id, TurnMetrics)
                .join(Turn, col(Turn.id) == col(TurnMetrics.turn_id))
                .where(col(Turn.session_id).in_(session_ids))
                .order_by(col(TurnMetrics.turn_id))
            )
            return [(sid, m) for sid, m in db.exec(query)]

    def llm_calls_of(self, session_ids: Sequence[str]) -> list[LLMCall]:
        with self._db() as db:
            query = select(LLMCall).where(col(LLMCall.session_id).in_(session_ids))
            return list(db.exec(query.order_by(col(LLMCall.id))))
