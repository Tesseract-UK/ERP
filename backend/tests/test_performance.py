"""Regression checks for the 2026-11 performance work: round trips and query counts."""
from contextlib import contextmanager

from fastapi.testclient import TestClient
from sqlalchemy import event

from app.database import engine
from app.main import app
from app.session_service import create_user_session


@contextmanager
def count_queries():
    """Count SQL statements the app sends while the block runs."""
    statements = []

    def _record(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", _record)


def _cookie_client(org, user, *, with_access=True):
    """A browser-like client holding the session cookies a Google login sets."""
    access, refresh = create_user_session(org.db, user)
    org.db.commit()
    client = TestClient(app)
    if with_access:
        client.cookies.set("hrms_session", access, domain="testserver.local", path="/")
    client.cookies.set("hrms_refresh", refresh, domain="testserver.local", path="/auth")
    return client, refresh


# ---------- issue 1: /auth/me renews in one round trip ----------

def test_me_with_valid_access_cookie(org):
    client, _ = _cookie_client(org, org.alice)
    r = client.get("/auth/me")
    assert r.status_code == 200 and r.json()["email"] == "alice@tesseractuk.in"


def test_me_without_access_cookie_renews_in_one_call(org):
    """The access cookie expired (browser deleted it) — /auth/me must answer 200
    and set fresh cookies, instead of 401 → /auth/refresh → /auth/me."""
    client, old_refresh = _cookie_client(org, org.alice, with_access=False)
    r = client.get("/auth/me")
    assert r.status_code == 200, r.text
    assert r.json()["email"] == "alice@tesseractuk.in"
    set_cookies = r.headers.get_list("set-cookie")
    assert any(c.startswith("hrms_session=") for c in set_cookies)
    assert any(c.startswith("hrms_refresh=") for c in set_cookies)
    new_refresh = client.cookies.get("hrms_refresh")
    assert new_refresh and new_refresh != old_refresh
    # The renewed access cookie works for ordinary API calls.
    assert client.get("/notifications").status_code == 200


def test_me_logged_out_is_401(org):
    assert TestClient(app).get("/auth/me").status_code == 401


def test_me_with_replayed_refresh_token_revokes_session(org):
    client, old_refresh = _cookie_client(org, org.alice, with_access=False)
    assert client.get("/auth/me").status_code == 200
    attacker = TestClient(app)
    attacker.cookies.set("hrms_refresh", old_refresh, domain="testserver.local", path="/auth")
    assert attacker.get("/auth/me").status_code == 401
    # Replay revoked the whole session, including the legitimate renewed one.
    client.cookies.delete("hrms_session")
    assert client.get("/auth/me").status_code == 401


def test_me_with_bad_bearer_does_not_rotate(org):
    client, refresh = _cookie_client(org, org.alice, with_access=False)
    r = client.get("/auth/me", headers={"Authorization": "Bearer nonsense"})
    assert r.status_code == 401
    # Refresh cookie was not consumed, so a normal call still renews.
    assert client.get("/auth/me").status_code == 200


# ---------- issue 8: authenticating a request is one query ----------

def test_auth_check_is_single_query(org):
    from app.deps import _get_user_from_token
    access, _ = create_user_session(org.db, org.alice)
    org.db.commit()
    with count_queries() as q:
        user = _get_user_from_token(access, org.db)
    assert user is not None and user.id == org.alice.id
    assert len(q) == 1


def test_auth_rejects_revoked_expired_and_inactive(org):
    from datetime import datetime, timedelta
    from app.deps import _get_user_from_token
    from app.models import AuthSession
    from app.session_service import session_id_from_token

    for mutate in (
        lambda s, u: setattr(s, "revoked_at", datetime.utcnow()),
        lambda s, u: setattr(s, "expires_at", datetime.utcnow() - timedelta(seconds=1)),
        lambda s, u: setattr(u, "is_active", False),
    ):
        access, _ = create_user_session(org.db, org.bob)
        org.db.commit()
        session = org.db.get(AuthSession, session_id_from_token(access))
        mutate(session, org.bob)
        org.db.commit()
        assert _get_user_from_token(access, org.db) is None
        org.bob.is_active = True
        org.db.commit()

    # A token naming another user's session is rejected.
    alice_access, _ = create_user_session(org.db, org.alice)
    org.db.commit()
    import jwt
    from app.config import JWT_ALGORITHM, SECRET_KEY
    forged = jwt.encode({**jwt.decode(alice_access, SECRET_KEY, algorithms=[JWT_ALGORITHM]),
                         "sub": str(org.bob.id)}, SECRET_KEY, algorithm=JWT_ALGORITHM)
    assert _get_user_from_token(forged, org.db) is None


# ---------- issue 9: dashboard numbers unchanged, far fewer queries ----------

def _dashboard_fixture(org):
    from datetime import datetime, timedelta
    from app.attendance_location import attendance_now
    from app.models import Attendance, LeaveRequest, RegularizationRequest, WFHRequest
    from conftest import next_weekday

    today = attendance_now().date()
    db = org.db
    later = next_weekday(10)
    # Alice: 2 pending leaves, 1 pending WFH; Bob: 1 pending regularization.
    for _ in range(2):
        db.add(LeaveRequest(user_id=org.alice.id, leave_type="casual", start_date=later,
                            end_date=later, days=1, reason="x", status="pending"))
    db.add(WFHRequest(user_id=org.alice.id, date=later, reason="x", status="pending"))
    db.add(RegularizationRequest(user_id=org.bob.id, date=today - timedelta(days=3),
                                 requested_check_in=datetime.now(), reason="x", status="pending"))
    # Carol (other manager's report) — must not count for org.manager.
    db.add(WFHRequest(user_id=org.carol.id, date=later, reason="x", status="pending"))
    # Today: Alice checked in late, Bob on approved leave, Carol approved WFH.
    db.add(Attendance(user_id=org.alice.id, date=today, check_in=datetime.now(), is_late=True,
                      status="present", work_hours=0, break_minutes=0, overtime_hours=0))
    db.add(LeaveRequest(user_id=org.bob.id, leave_type="sick", start_date=today, end_date=today,
                        days=1, reason="x", status="approved"))
    db.add(WFHRequest(user_id=org.carol.id, date=today, reason="x", status="approved"))
    # Birthdays: Bob in 5 days (shown), Alice in 40 days (not shown).
    org.bob.date_of_birth = (today + timedelta(days=5)).replace(year=1990)
    org.alice.date_of_birth = (today + timedelta(days=40)).replace(year=1992)
    db.commit()


def test_dashboard_numbers(org):
    _dashboard_fixture(org)

    alice = org.client(org.alice).get("/dashboard").json()
    p = alice["pending_requests"]
    assert (p["leave"], p["wfh"], p["regularization"], p["total"]) == (2, 1, 0, 3)
    assert p["awaiting_my_review"] == 0
    assert [b["name"] for b in alice["birthdays"]] == ["Bob"]

    mgr = org.client(org.manager).get("/dashboard").json()
    assert mgr["pending_requests"]["awaiting_my_review"] == 4  # alice 3 + bob 1, not carol
    assert mgr["team"] == {"total_members": 2, "present_today": 1, "late_today": 1,
                           "on_leave_today": 1, "wfh_today": 0}

    admin = org.client(org.admin).get("/dashboard").json()
    assert admin["pending_requests"]["awaiting_my_review"] == 5  # everyone's
    org_snap = admin["organization"]
    assert org_snap["total_members"] == 9
    assert (org_snap["present_today"], org_snap["late_today"],
            org_snap["on_leave_today"], org_snap["wfh_today"]) == (1, 1, 1, 1)
    assert any(u["email"] == "pending@tesseractuk.in" for u in admin["pending_onboarding"])


def test_dashboard_query_budget(org):
    _dashboard_fixture(org)
    for user, budget in ((org.alice, 12), (org.manager, 12), (org.hr, 14)):  # was 18 / 22 / 24
        client = org.client(user)
        with count_queries() as q:
            assert client.get("/dashboard").status_code == 200
        assert len(q) <= budget, (user.email, len(q))


# ---------- issue 7: attendance breaks are not loaded row by row ----------

def _attendance_days(org, user, days):
    from datetime import datetime, timedelta
    from app.attendance_location import attendance_now
    from app.models import Attendance, AttendanceBreak
    today = attendance_now().date()
    for offset in range(days):
        day = today - timedelta(days=offset)
        start = datetime.combine(day, datetime.min.time()).replace(hour=9)
        att = Attendance(user_id=user.id, date=day, check_in=start,
                         check_out=start + timedelta(hours=9), status="present",
                         work_hours=8, break_minutes=30, overtime_hours=0, is_late=False)
        org.db.add(att)
        org.db.flush()
        org.db.add(AttendanceBreak(attendance_id=att.id, start_time=start + timedelta(hours=4),
                                   end_time=start + timedelta(hours=4, minutes=30)))
    org.db.commit()


def test_team_attendance_query_count_does_not_grow_with_rows(org):
    client = org.client(org.manager)
    _attendance_days(org, org.alice, 2)
    with count_queries() as few:
        small = client.get("/team/attendance").json()
    _attendance_days(org, org.bob, 6)
    with count_queries() as many:
        big = client.get("/team/attendance").json()
    assert len(big["items"]) > len(small["items"])
    assert all(len(item["breaks"]) == 1 for item in big["items"])
    assert len(many) == len(few), (len(few), len(many))


# ---------- issue 10: conversation list reads only the newest comment ----------

def _conversations_fixture(org, threads=3, comments_each=4):
    from conftest import next_weekday
    alice = org.client(org.alice)
    mgr = org.client(org.manager)
    ids = []
    for i in range(threads):
        day = next_weekday(10 + i * 3).isoformat()
        r = alice.post("/leaves", json={"leave_type": "casual", "start_date": day, "end_date": day,
                                        "reason": f"Trip {i}", "mentioned_user_ids": [org.hr.id]})
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
        for j in range(comments_each):
            assert mgr.post(f"/conversations/leave/{ids[-1]}/comments",
                            json={"body": f"note {i}.{j}"}).status_code == 200
    # One thread with no comments at all (falls back to the reason).
    alice.post("/wfh", json={"date": next_weekday(40).isoformat(), "reason": "Plumber"})
    return ids


def test_conversation_list_contents(org):
    _conversations_fixture(org)
    items = org.client(org.manager).get("/conversations").json()
    leaves = [i for i in items if i["kind"] == "leave"]
    assert len(leaves) == 3
    for item in leaves:
        n = item["heading"]
        assert item["message_count"] >= 4
        assert item["last_message"].startswith("Manager: note ") and item["last_message"].endswith(".3")
    wfh = [i for i in items if i["kind"] == "wfh"][0]
    assert wfh["message_count"] == 0 and wfh["last_message"] == "Alice: Plumber"
    hr_items = org.client(org.hr).get("/conversations").json()
    assert {i["kind"] for i in hr_items} == {"leave"} and all(i["tagged"] for i in hr_items)


def test_conversation_list_queries_do_not_grow_with_comments(org):
    ids = _conversations_fixture(org, threads=2, comments_each=1)
    client = org.client(org.admin)
    with count_queries() as before:
        client.get("/conversations?scope=all")
    mgr = org.client(org.manager)
    for leave_id in ids:
        for k in range(10):
            mgr.post(f"/conversations/leave/{leave_id}/comments", json={"body": f"more {k}"})
    with count_queries() as after:
        items = client.get("/conversations?scope=all").json()
    assert len(after) == len(before)
    assert all(i["last_message"] == "Manager: more 9" for i in items if i["kind"] == "leave")


# ---------- attendance report: department filter applied in SQL ----------

def test_attendance_report_department_filter(org):
    from app.attendance_location import attendance_now
    from app.models import Department
    dept = Department(name="Engineering")
    org.db.add(dept)
    org.db.flush()
    org.alice.department_id = dept.id
    org.db.commit()
    _attendance_days(org, org.alice, 3)
    _attendance_days(org, org.bob, 3)
    today = attendance_now().date()
    hr = org.client(org.hr)
    q = f"/hr/reports/attendance?year={today.year}&month={today.month}"

    rows = hr.get(f"{q}&department_id={dept.id}").json()
    assert [r["employee"] for r in rows] == ["Alice"]
    expected_days = sum(1 for d in range(3)
                        if (today.toordinal() - d) >= today.replace(day=1).toordinal())
    assert rows[0]["days_present"] == expected_days

    everyone = {r["employee"]: r for r in hr.get(q).json()}
    assert everyone["Bob"]["days_present"] == expected_days
    assert everyone["Carol"]["days_present"] == 0
    with count_queries() as queries:
        hr.get(f"{q}&department_id={dept.id}")
    fetched = [s for s in queries if "FROM attendance" in s]
    assert len(fetched) == 1 and "IN (SELECT users.id" in " ".join(fetched[0].split())
    assert not any("attendance_breaks" in s for s in queries)


# ---------- approvals team history: reports resolved in SQL ----------

def test_team_history_scoping(org):
    _dashboard_fixture(org)
    mgr = org.client(org.manager).get("/approvals/team-history").json()
    assert {i["user"]["full_name"] for i in mgr} == {"Alice", "Bob"}
    other = org.client(org.other_manager).get("/approvals/team-history").json()
    assert {i["user"]["full_name"] for i in other} == {"Carol"}
    assert org.client(org.hr).get("/approvals/team-history").status_code == 403
    admin = org.client(org.admin).get("/approvals/team-history").json()
    assert {i["user"]["full_name"] for i in admin} == {"Alice", "Bob", "Carol"}
    lonely = org.client(org.manager)  # manager with reports, sanity on count
    with count_queries() as q:
        lonely.get("/approvals/team-history")
    assert len(q) == 4  # auth + one per request kind


# ---------- responses are compressed ----------

def test_large_json_is_gzipped_and_csv_still_downloads(org):
    _conversations_fixture(org)
    client = org.client(org.admin)
    r = client.get("/conversations?scope=all", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
    assert len(r.json()) == 4  # httpx decodes transparently
    small = client.get("/health", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in small.headers
    from app.attendance_location import attendance_now
    today = attendance_now().date()
    csv = org.client(org.hr).get(
        f"/hr/reports/attendance?year={today.year}&month={today.month}&format=csv")
    assert csv.status_code == 200 and csv.text.startswith("employee")


# ---------- startup: one-time backfill does not rerun on every boot ----------

def test_participant_backfill_runs_once(org):
    import json
    from app.main import _backfill_conversation_participants, _BACKFILL_MARKER
    from app.models import CompanySetting, LeaveRequest, RequestParticipant
    from conftest import next_weekday

    day = next_weekday(10)
    legacy = LeaveRequest(user_id=org.alice.id, leave_type="casual", start_date=day, end_date=day,
                          days=1, reason="old", status="pending",
                          mentions_json=json.dumps([org.hr.id]))
    org.db.add(legacy)
    org.db.commit()

    _backfill_conversation_participants()
    org.db.expire_all()
    rows = org.db.query(RequestParticipant).filter_by(kind="leave", request_id=legacy.id).all()
    assert [r.user_id for r in rows] == [org.hr.id]
    assert org.db.query(CompanySetting).filter_by(key=_BACKFILL_MARKER).count() == 1

    # Second boot: marker present, so nothing is scanned or re-added.
    for row in rows:
        org.db.delete(row)
    org.db.commit()
    with count_queries() as q:
        _backfill_conversation_participants()
    assert len(q) == 1
    assert org.db.query(RequestParticipant).count() == 0


# ---------- 2026-12: browsers cache the CORS preflight for a day ----------

def test_cors_preflight_is_cached_by_browsers():
    r = TestClient(app).options("/leaves", headers={
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    })
    assert r.status_code == 200
    assert r.headers["access-control-max-age"] == "86400"
