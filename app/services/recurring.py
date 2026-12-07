"""Recurring invoices: generate invoices from a template on a schedule.

`run_due` is safe to call from several server workers at once: each schedule row is locked
(FOR UPDATE SKIP LOCKED on PostgreSQL) while its invoices are generated.
"""
import calendar
import logging
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Organization, RecurringInvoice
from .documents import create_document, post_document
from .ledger import LedgerError

log = logging.getLogger(__name__)
FREQUENCIES = {"week", "month", "quarter", "year"}


def occurrence_date(start: date, frequency: str, interval: int, n: int) -> date:
    """The n-th occurrence (0 = start). Month-based schedules keep the start day, clamped to month end."""
    if frequency == "week":
        return start + timedelta(weeks=interval * n)
    months = {"month": 1, "quarter": 3, "year": 12}[frequency] * interval * n
    y, m = divmod(start.month - 1 + months, 12)
    year, month = start.year + y, m + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def validate(data: dict) -> None:
    if data["frequency"] not in FREQUENCIES:
        raise LedgerError(f"frequency must be one of {', '.join(sorted(FREQUENCIES))}")
    if data.get("interval", 1) < 1:
        raise LedgerError("interval must be at least 1")
    if data.get("end_date") and data["end_date"] < data["start_date"]:
        raise LedgerError("end_date is before start_date")
    if not data["template"].get("lines"):
        raise LedgerError("A recurring invoice needs at least one line")


def run_due(db: Session, today: date, org_id: int | None = None, max_per_schedule: int = 60) -> list[int]:
    """Create every invoice due up to `today`. Returns the new invoice ids. Commits per schedule."""
    from .email import send_document_email  # local import: email depends on documents

    due = select(RecurringInvoice.id).where(RecurringInvoice.active.is_(True), RecurringInvoice.next_date <= today)
    if org_id:
        due = due.where(RecurringInvoice.org_id == org_id)
    ids = db.execute(due.order_by(RecurringInvoice.id)).scalars().all()
    db.commit()
    created: list[int] = []
    for sid in ids:
        # Lock one schedule at a time; another worker already on it is skipped, not waited for.
        sched = db.execute(select(RecurringInvoice).where(
            RecurringInvoice.id == sid, RecurringInvoice.active.is_(True), RecurringInvoice.next_date <= today)
            .with_for_update(skip_locked=True).execution_options(populate_existing=True)).scalar_one_or_none()
        if sched is None:
            db.rollback()
            continue
        org = db.get(Organization, sched.org_id)
        made = 0
        try:
            while sched.active and sched.next_date <= today and made < max_per_schedule:
                if sched.end_date and sched.next_date > sched.end_date:
                    sched.active = False
                    break
                tpl = sched.template
                with db.begin_nested():  # one bad occurrence does not undo earlier ones
                    inv = create_document(db, org, "invoice", {
                        "contact_id": sched.contact_id, "issue_date": sched.next_date,
                        "due_date": sched.next_date + timedelta(days=sched.due_days),
                        "currency": tpl.get("currency"), "exchange_rate": tpl.get("exchange_rate"),
                        "place_of_supply": tpl.get("place_of_supply"), "notes": tpl.get("notes"),
                        "round_off": tpl.get("round_off"), "lines": tpl["lines"], "recurring_id": sched.id,
                    }, None)
                    if sched.auto_approve:
                        post_document(db, org, inv, None)
                created.append(inv.id)
                made += 1
                sched.last_document_id, sched.last_error = inv.id, None
                sched.occurrences += 1
                sched.next_date = occurrence_date(sched.start_date, sched.frequency, sched.interval, sched.occurrences)
                if sched.auto_email and sched.auto_approve:
                    try:
                        send_document_email(db, org, inv, None, None, None, None)
                    except Exception as e:  # noqa: BLE001 - email failure must not stop invoicing
                        sched.last_error = f"Invoice created but email failed: {e}"
            if sched.end_date and sched.next_date > sched.end_date:
                sched.active = False
        except LedgerError as e:
            sched.last_error = str(e)
            log.warning("recurring invoice %s failed: %s", sched.id, e)
        db.commit()
    return created
