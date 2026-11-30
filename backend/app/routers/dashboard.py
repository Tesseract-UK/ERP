"""Role-aware dashboard: one endpoint returns everything the home page needs,
keeping the number of API calls minimal."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, literal, select, union_all
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..attendance_location import attendance_now, get_geofence_settings
from ..models import (
    Announcement, Attendance, CompanyWFHDay, EmployeeRequest, Holiday, LeaveRequest, RegularizationRequest,
    User, WFHRequest,
)
from ..serializers import announcement_out, attendance_out, holiday_out, user_brief
from .leaves import compute_balances

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _pending_counts(db: Session, user: User) -> dict:
    """The user's own open requests, plus what is waiting on their decision.

    One UNION ALL round trip instead of seven separate COUNT queries.
    """
    reports = select(User.id).where(User.manager_id == user.id)
    parts = []
    for key, model in [("leave", LeaveRequest), ("wfh", WFHRequest),
                       ("regularization", RegularizationRequest)]:
        parts.append(select(literal(key).label("k"), func.count(model.id).label("n"))
                     .where(model.status == "pending", model.user_id == user.id))
        review = select(literal(f"review_{key}").label("k"), func.count(model.id).label("n")) \
            .where(model.status == "pending", model.user_id != user.id)
        if user.role != "admin":
            review = review.where(model.user_id.in_(reports))
        parts.append(review)
    parts.append(select(literal("employee_request").label("k"),
                        func.count(EmployeeRequest.id).label("n"))
                 .where(EmployeeRequest.requester_id == user.id,
                        EmployeeRequest.status.in_(["open", "in_progress"])))
    found = {k: n or 0 for k, n in db.execute(union_all(*parts)).all()}

    counts = {key: found.get(key, 0) for key in ("leave", "wfh", "regularization")}
    counts["total"] = sum(counts.values()) + found.get("employee_request", 0)
    counts["awaiting_my_review"] = sum(
        found.get(f"review_{key}", 0) for key in ("leave", "wfh", "regularization"))
    counts["employee_request"] = found.get("employee_request", 0)
    return counts


def _team_snapshot(db: Session, members) -> dict:
    """Headcount, present, late, on leave and WFH today — one round trip.

    `members` is a SELECT of user ids, used as a subquery, so the ids are
    never loaded into Python.
    """
    today = attendance_now().date()
    at_today = (Attendance.user_id.in_(members), Attendance.date == today)
    parts = [
        select(literal("total_members").label("k"), func.count(User.id).label("n"))
        .where(User.id.in_(members)),
        select(literal("present_today").label("k"), func.count(Attendance.id).label("n"))
        .where(*at_today, Attendance.check_in.isnot(None)),
        select(literal("late_today").label("k"), func.count(Attendance.id).label("n"))
        .where(*at_today, Attendance.is_late.is_(True)),
        select(literal("on_leave_today").label("k"), func.count(LeaveRequest.id).label("n"))
        .where(LeaveRequest.user_id.in_(members), LeaveRequest.status == "approved",
               LeaveRequest.start_date <= today, LeaveRequest.end_date >= today),
        select(literal("wfh_today").label("k"), func.count(WFHRequest.id).label("n"))
        .where(WFHRequest.user_id.in_(members), WFHRequest.status == "approved",
               WFHRequest.date == today),
    ]
    found = {k: n or 0 for k, n in db.execute(union_all(*parts)).all()}
    return {key: found.get(key, 0) for key in
            ("total_members", "present_today", "late_today", "on_leave_today", "wfh_today")}


@router.get("")
def dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    today = attendance_now().date()
    in_30 = today + timedelta(days=30)

    holidays = db.query(Holiday).filter(Holiday.date >= today, Holiday.date <= in_30) \
        .order_by(Holiday.date).limit(5).all()
    announcements = db.query(Announcement) \
        .order_by(Announcement.created_at.desc()).limit(5).all()

    # Colleagues with birthdays in the next 14 days (month/day comparison).
    upcoming_bdays = []
    # Two columns only — not whole User rows with their eager joins.
    for full_name, born in db.query(User.full_name, User.date_of_birth).filter(
            User.is_active.is_(True), User.date_of_birth.isnot(None)).all():
        try:
            bday = born.replace(year=today.year)
        except ValueError:  # Feb 29
            bday = born.replace(year=today.year, day=28)
        if bday < today:
            try:
                bday = born.replace(year=today.year + 1)
            except ValueError:
                bday = born.replace(year=today.year + 1, day=28)
        if (bday - today).days <= 14:
            upcoming_bdays.append({"name": full_name, "date": bday.isoformat()})
    upcoming_bdays.sort(key=lambda b: b["date"])

    att_today = db.query(Attendance).filter(Attendance.user_id == user.id,
                                            Attendance.date == today).first()
    payload = {
        "user": user_brief(user),
        "today_attendance": attendance_out(att_today) if att_today else None,
        "recheck_in_seconds": max(
            0,
            min(60, 60 - int((attendance_now() - att_today.check_out).total_seconds())),
        ) if att_today and att_today.check_out else 0,
        "location_policy": {
            "max_gps_accuracy_meters": get_geofence_settings(db)[
                "max_gps_accuracy_meters"
            ],
        },
        "balances": compute_balances(db, user.id),
        "pending_requests": _pending_counts(db, user),
        "upcoming_holidays": [holiday_out(h) for h in holidays],
        "upcoming_company_wfh": [
            {"id": d.id, "date": d.date.isoformat(), "note": d.note}
            for d in db.query(CompanyWFHDay).filter(CompanyWFHDay.date >= today,
                                                     CompanyWFHDay.date <= in_30)
            .order_by(CompanyWFHDay.date).limit(5).all()
        ],
        "birthdays": upcoming_bdays[:8],
        "announcements": [announcement_out(a) for a in announcements],
    }

    if user.role == "manager":
        payload["team"] = _team_snapshot(db, select(User.id).where(
            User.manager_id == user.id, User.is_active.is_(True)))

    if user.role in ("hr", "admin"):
        payload["organization"] = _team_snapshot(
            db, select(User.id).where(User.is_active.is_(True)))
        payload["recent_employees"] = [
            user_brief(u) for u in db.query(User).order_by(User.created_at.desc()).limit(5).all()]
        payload["pending_onboarding"] = [
            user_brief(u) for u in db.query(User).filter(
                User.is_active.is_(True), User.role != "admin", User.manager_id.is_(None)
            ).order_by(User.created_at.desc()).limit(20).all()]

    return payload
