"""Engine setup and a small repository. Calls are synchronous (SQLite, a few ms)."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, func, inspect, text
from sqlmodel import Session as DBSession
from sqlmodel import SQLModel, col, create_engine, select

from app.models import (
    DrillAttempt,
    ErrorRecord,
    FluencyRecord,
    LessonSession,
    LLMCall,
    Session,
    SkillObservation,
    SkillReview,
    SkillState,
    SpeechCall,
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

    def create_session(
        self,
        session_id: str,
        topic: str | None,
        is_test: bool = False,
        origin: str | None = None,
        mode: str = "free",
        scenario_id: str | None = None,
        level: str | None = None,
    ) -> None:
        with self._db() as db:
            db.add(
                Session(
                    id=session_id,
                    topic=topic,
                    is_test=is_test,
                    origin=origin,
                    mode=mode,
                    scenario_id=scenario_id,
                    level=level,
                )
            )
            db.commit()

    def end_session(self, session_id: str, rtt_ms: float | None = None) -> None:
        """Marks the call as over. `rtt_ms`: the network round trip measured on this
        connection (kept from an earlier connection of a resumed call if None)."""
        with self._db() as db:
            row = db.get(Session, session_id)
            if row is None:
                return
            if row.ended_at is None:
                row.ended_at = datetime.now(UTC)
            if rtt_ms is not None:
                row.rtt_ms = rtt_ms
            db.commit()

    def get_session(self, session_id: str) -> Session | None:
        with self._db() as db:
            return db.get(Session, session_id)

    def reopen_session(self, session_id: str) -> None:
        """A cut-off call continues: it is live again until the next disconnect."""
        with self._db() as db:
            row = db.get(Session, session_id)
            if row is not None:
                row.ended_at = None
                db.commit()

    def set_history_summary(self, session_id: str, summary: str, upto: int) -> None:
        with self._db() as db:
            row = db.get(Session, session_id)
            if row is not None:
                row.history_summary = summary
                row.history_summarized_upto = upto
                db.commit()

    def set_scene_state(self, session_id: str, goals_met: Sequence[str], twist_used: bool) -> None:
        with self._db() as db:
            row = db.get(Session, session_id)
            if row is not None:
                row.goals_met = ",".join(goals_met)
                row.twist_used = twist_used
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

    def add_speech_call(self, call: SpeechCall) -> None:
        with self._db() as db:
            db.add(call)
            db.commit()

    def speech_chars_since(self, provider: str, since: datetime) -> int:
        """Characters sent to a voice provider; failed and cancelled requests count too
        (they may be billed)."""
        with self._db() as db:
            query = select(func.coalesce(func.sum(SpeechCall.chars), 0)).where(
                SpeechCall.provider == provider, SpeechCall.created_at >= since
            )
            return int(db.exec(query).one())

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
        update_profile: bool = True,
    ) -> None:
        """Stores one analyzed answer and updates the skill scores, in one transaction.
        `well_used`: (skill, area) pairs used correctly. With `update_profile=False`
        (test sessions) the observations are recorded but the scores stay as they are."""
        updates: list[tuple[str, str, bool, int | None]] = [
            (e.skill, e.area, False, e.severity) for e in errors
        ]
        updates += [(skill, area, True, None) for skill, area in well_used]
        with self._db() as db:
            for error in errors:
                db.add(error)
            states: dict[str, SkillState] = {}
            for skill, area, correct, severity in updates:
                self._observe(
                    db,
                    states,
                    SkillObservation(
                        user_id=user_id,
                        session_id=session_id,
                        turn_id=turn_id,
                        skill=skill,
                        area=area,
                        correct=correct,
                        severity=severity,
                        score_after=0,
                    ),
                    alpha,
                    update_profile,
                )
            if fluency is not None:
                db.add(fluency)
            session = db.get(Session, session_id)
            if session is not None:
                session.answers += 1
            db.commit()

    @staticmethod
    def _observe(
        db: DBSession,
        states: dict[str, SkillState],
        obs: SkillObservation,
        alpha: float,
        update_profile: bool,
    ) -> None:
        """Adds an observation and moves its skill's score (`states`: the rows already
        changed in this transaction). With `update_profile=False` the observation keeps
        the score it would give, but the stored score stays as it is."""
        state = states.get(obs.skill) or db.get(SkillState, (obs.user_id, obs.skill))
        if state is None:
            state = SkillState(
                user_id=obs.user_id, skill=obs.skill, area=obs.area, score=INITIAL_SCORE
            )
        elif not update_profile and obs.skill not in states:
            # A loaded row is saved on commit when it changes: work on a copy.
            state = SkillState.model_validate(state.model_dump())
        state.score = update_score(
            state.score, correct=obs.correct, severity=obs.severity or 1, alpha=alpha
        )
        state.n_observations += 1
        state.updated_at = datetime.now(UTC)
        states[obs.skill] = state
        if update_profile:
            db.add(state)
        obs.score_after = state.score
        db.add(obs)

    def observe_skill(self, obs: SkillObservation, alpha: float, update_profile: bool) -> None:
        """One observation outside an analyzed answer (a lesson drill)."""
        with self._db() as db:
            self._observe(db, {}, obs, alpha, update_profile)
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
        """Observations of real calls (test sessions left out), oldest first."""
        with self._db() as db:
            query = (
                select(SkillObservation)
                .join(Session, col(Session.id) == col(SkillObservation.session_id))
                .where(SkillObservation.user_id == user_id, col(Session.is_test).is_(False))
                .order_by(col(SkillObservation.id))
            )
            return list(db.exec(query))

    def user_errors(self, user_id: str) -> list[ErrorRecord]:
        with self._db() as db:
            query = (
                select(ErrorRecord)
                .join(Session, col(Session.id) == col(ErrorRecord.session_id))
                .where(Session.user_id == user_id, col(Session.is_test).is_(False))
                .order_by(col(ErrorRecord.id))
            )
            return list(db.exec(query))

    def user_fluency(self, user_id: str) -> list[tuple[Session, FluencyRecord]]:
        """Fluency of every analyzed answer of real calls, with its call, oldest first."""
        with self._db() as db:
            query = (
                select(Session, FluencyRecord)
                .join(FluencyRecord, col(FluencyRecord.session_id) == col(Session.id))
                .where(Session.user_id == user_id, col(Session.is_test).is_(False))
                .order_by(col(Session.started_at), col(FluencyRecord.turn_id))
            )
            return [(s, f) for s, f in db.exec(query)]

    def recent_sessions_with_metrics(
        self, user_id: str, limit: int | None, mode: str | None = None
    ) -> list[Session]:
        """The last `limit` calls (all when None) with at least one measured turn,
        newest first; only those of `mode` ("free", "roleplay") when given."""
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
            if mode is not None:
                query = query.where(Session.mode == mode)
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

    def speech_calls_of(self, session_ids: Sequence[str]) -> list[SpeechCall]:
        with self._db() as db:
            query = select(SpeechCall).where(col(SpeechCall.session_id).in_(session_ids))
            return list(db.exec(query.order_by(col(SpeechCall.id))))

    # --- cleaning the profile (scripts/profile_cleanup.py) ------------------------

    def sessions(self, user_id: str) -> list[Session]:
        with self._db() as db:
            query = select(Session).where(Session.user_id == user_id)
            return list(db.exec(query.order_by(col(Session.started_at))))

    # --- lessons (v2, phase 4) -------------------------------------------------------

    def create_lesson(self, lesson: LessonSession) -> LessonSession:
        with self._db() as db:
            db.add(lesson)
            db.commit()
            db.refresh(lesson)
            return lesson

    def save_lesson(self, lesson: LessonSession) -> None:
        with self._db() as db:
            db.merge(lesson)
            db.commit()

    def get_lesson(self, session_id: str) -> LessonSession | None:
        with self._db() as db:
            query = select(LessonSession).where(LessonSession.session_id == session_id)
            return db.exec(query).first()

    def add_drill_attempt(self, attempt: DrillAttempt) -> None:
        with self._db() as db:
            db.add(attempt)
            db.commit()

    def drill_attempts(self, lesson_id: int) -> list[DrillAttempt]:
        with self._db() as db:
            query = select(DrillAttempt).where(DrillAttempt.lesson_id == lesson_id)
            return list(db.exec(query.order_by(col(DrillAttempt.id))))

    def user_lessons(self, user_id: str) -> list[tuple[LessonSession, list[DrillAttempt]]]:
        """Lessons of real calls (test sessions left out) with their graded answers,
        oldest first."""
        with self._db() as db:
            query = (
                select(LessonSession)
                .join(Session, col(Session.id) == col(LessonSession.session_id))
                .where(Session.user_id == user_id, col(Session.is_test).is_(False))
                .order_by(col(LessonSession.id))
            )
            lessons = list(db.exec(query))
            ids = [lesson.id for lesson in lessons]
            attempts = db.exec(
                select(DrillAttempt)
                .where(col(DrillAttempt.lesson_id).in_(ids))
                .order_by(col(DrillAttempt.id))
            )
            by_lesson: dict[int, list[DrillAttempt]] = defaultdict(list)
            for attempt in attempts:
                by_lesson[attempt.lesson_id].append(attempt)
            return [(lesson, by_lesson[lesson.id or 0]) for lesson in lessons]

    def skill_reviews(self, user_id: str) -> list[SkillReview]:
        with self._db() as db:
            return list(db.exec(select(SkillReview).where(SkillReview.user_id == user_id)))

    def set_skill_review(
        self, user_id: str, skill: str, box: int, next_due: datetime, last_result: str
    ) -> None:
        with self._db() as db:
            row = db.get(SkillReview, (user_id, skill)) or SkillReview(
                user_id=user_id, skill=skill, next_due=next_due, last_result=last_result
            )
            row.box, row.next_due, row.last_result = box, next_due, last_result
            row.updated_at = datetime.now(UTC)
            db.add(row)
            db.commit()

    def demote_reviews(self, user_id: str, skills: Sequence[str], next_due: datetime) -> list[str]:
        """An error in a call sends these skills back to box 1, if they have a review.
        Returns the skills that had one."""
        demoted = []
        with self._db() as db:
            for skill in dict.fromkeys(skills):
                row = db.get(SkillReview, (user_id, skill))
                if row is None:
                    continue
                row.box, row.next_due, row.last_result = 1, next_due, "call_error"
                row.updated_at = datetime.now(UTC)
                db.add(row)
                demoted.append(skill)
            db.commit()
        return demoted

    def set_test_sessions(self, session_ids: Sequence[str], is_test: bool = True) -> int:
        """Marks calls as tests (or back as real ones). Returns how many changed."""
        changed = 0
        with self._db() as db:
            for session_id in session_ids:
                row = db.get(Session, session_id)
                if row is not None and row.is_test != is_test:
                    row.is_test = is_test
                    changed += 1
            db.commit()
        return changed

    def rebuild_profile(self, user_id: str, alpha: float) -> int:
        """Recomputes every skill score from scratch by replaying the observations of
        real calls in order (the same update as during a call), and rewrites their
        `score_after`. Observations of test sessions keep their value but no longer
        count. Returns the number of skills."""
        with self._db() as db:
            for old in db.exec(select(SkillState).where(SkillState.user_id == user_id)):
                db.delete(old)
            db.flush()
            query = (
                select(SkillObservation)
                .join(Session, col(Session.id) == col(SkillObservation.session_id))
                .where(SkillObservation.user_id == user_id, col(Session.is_test).is_(False))
                .order_by(col(SkillObservation.id))
            )
            states: dict[str, SkillState] = {}
            for obs in db.exec(query):
                state = states.get(obs.skill)
                if state is None:
                    state = SkillState(
                        user_id=user_id, skill=obs.skill, area=obs.area, score=INITIAL_SCORE
                    )
                    states[obs.skill] = state
                state.score = update_score(
                    state.score, correct=obs.correct, severity=obs.severity or 1, alpha=alpha
                )
                state.n_observations += 1
                state.updated_at = obs.created_at
                obs.score_after = state.score
                db.add(obs)
            for state in states.values():
                db.add(state)
            db.commit()
            return len(states)
