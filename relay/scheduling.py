from datetime import datetime, timedelta, timezone
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from .db import ScheduleRow, Session
from .models import Kind


def next_time(spec):
    now = datetime.now(timezone.utc)
    if spec.kind == "interval":
        if not spec.seconds:
            raise ValueError("Recurring schedules need a number of seconds")
        return now + timedelta(seconds=spec.seconds)
    if not spec.at:
        raise ValueError("One-time schedules need a timestamp")
    when = datetime.fromisoformat(spec.at)
    if when.tzinfo is None or when <= now:
        raise ValueError("Select a future timestamp with a timezone")
    return when.astimezone(timezone.utc)


class Scheduling:
    def __init__(self, runner):
        self.runner = runner
        self.scheduler = AsyncIOScheduler(timezone=timezone.utc)

    async def tick(self):
        now = datetime.now(timezone.utc)
        jobs = []
        with Session.begin() as db:
            due = db.scalars(select(ScheduleRow).where(
                ScheduleRow.active.is_(True), ScheduleRow.next_at <= now.isoformat())).all()
            for entry in due:
                try:
                    run_id, definition = self.runner.stage(db, entry.workflow_id, Kind.SCHEDULE)
                except (KeyError, ValueError):
                    entry.active = False
                    continue
                jobs.append((run_id, definition, {"schedule_id": entry.id, "scheduled_at": entry.next_at}))
                if entry.spec["kind"] == "once":
                    entry.active = False
                else:
                    entry.next_at = (now + timedelta(seconds=entry.spec["seconds"])).isoformat()
        for run_id, definition, data in jobs:
            self.runner.launch(run_id, definition, data)

    def start(self):
        self.scheduler.add_job(self.tick, "interval", seconds=1, max_instances=1, coalesce=True)
        self.scheduler.start()

    def stop(self):
        self.scheduler.shutdown(wait=False)


def schedule_data(row):
    return {"id": row.id, "workflow_id": row.workflow_id, "next_at": row.next_at,
            "active": row.active, **row.spec}
