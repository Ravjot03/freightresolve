"""All application time comes from here. It only moves when someone advances it."""

from datetime import datetime, timedelta

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.db.models import ClockState

START = datetime(2026, 12, 15, 9, 0)


class Clock:
    def __init__(self, engine: Engine):
        self.engine = engine

    def now(self) -> datetime:
        with Session(self.engine) as session:
            state = session.get(ClockState, 1)
            return state.now if state else START

    def advance(self, days: int) -> datetime:
        if days < 0:
            raise ValueError("the clock only moves forward")
        with Session(self.engine) as session, session.begin():
            state = session.get(ClockState, 1) or ClockState(id=1, now=START)
            state.now = state.now + timedelta(days=days)
            session.add(state)
            return state.now
