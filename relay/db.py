import os
from datetime import datetime, timezone
from dotenv import load_dotenv
from sqlalchemy import JSON, ForeignKey, String, Boolean, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

load_dotenv()


def now():
    return datetime.now(timezone.utc).isoformat()


engine = create_engine(os.getenv("RELAY_DATABASE_URL", "sqlite:///relay.db"))


@event.listens_for(engine, "connect")
def configure_sqlite(connection, record):
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


Session = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class WorkflowRow(Base):
    __tablename__ = "workflows"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    definition: Mapped[dict] = mapped_column(JSON)
    updated: Mapped[str] = mapped_column(String, default=now, onupdate=now)
    webhook: Mapped[str] = mapped_column(String, unique=True)


class RunRow(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    workflow_id: Mapped[str] = mapped_column(ForeignKey("workflows.id"), index=True)
    definition: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String)
    created: Mapped[str] = mapped_column(String, default=now)
    finished: Mapped[str | None] = mapped_column(String)
    result: Mapped[dict | None] = mapped_column(JSON)


class EventRow(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    time: Mapped[str] = mapped_column(String, default=now)
    node_id: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    detail: Mapped[dict | None] = mapped_column(JSON)


class ScheduleRow(Base):
    __tablename__ = "schedules"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    workflow_id: Mapped[str] = mapped_column(ForeignKey("workflows.id"), index=True)
    spec: Mapped[dict] = mapped_column(JSON)
    next_at: Mapped[str] = mapped_column(String)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class SettingRow(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String)


class ActionRow(Base):
    __tablename__ = "actions"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    state: Mapped[str] = mapped_column(String)
    result: Mapped[dict | None] = mapped_column(JSON)


def initialize():
    Base.metadata.create_all(engine)
