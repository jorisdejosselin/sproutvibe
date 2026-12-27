""" "Soil still wet": postponing a watering without marking it done."""

import asyncio
from datetime import datetime, timedelta

import pytest

import main
from models.push_subscription import PushSubscription
from models.setting import Setting
from models.watering import CareSchedule


@pytest.fixture()
def plant(client, auth_headers):
    return client.post("/plants/", json={"name": "Fern"}, headers=auth_headers).json()


@pytest.fixture()
def add(client, auth_headers, plant):
    """Create a schedule last done `days_ago` days ago; returns its URL."""

    def _add(days_ago=7, **fields):
        body = {
            "task_type": "water",
            "frequency_days": 7,
            "last_done_at": (datetime.utcnow() - timedelta(days=days_ago)).isoformat(),
            **fields,
        }
        r = client.post(
            f"/plants/{plant['id']}/schedules/", json=body, headers=auth_headers
        )
        assert r.status_code == 201
        return f"/plants/{plant['id']}/schedules/{r.json()['id']}"

    return _add


def _days_from_now(iso):
    return (datetime.fromisoformat(iso) - datetime.utcnow()).total_seconds() / 86400


def _age(db, days):
    """Pretend `days` pass by moving every stored date into the past."""
    s = db.query(CareSchedule).one()
    for field in ("last_done_at", "next_due_at", "snoozed_until", "created_at"):
        if getattr(s, field):
            setattr(s, field, getattr(s, field) - timedelta(days=days))
    db.commit()


@pytest.mark.parametrize("frequency,expected", [(2, 1), (7, 2), (14, 4), (30, 7)])
def test_default_snooze_scales_with_interval(
    client, auth_headers, add, frequency, expected
):
    url = add(days_ago=frequency, frequency_days=frequency)
    r = client.post(f"{url}/snooze", json={}, headers=auth_headers)
    assert r.status_code == 200
    assert _days_from_now(r.json()["next_due_at"]) == pytest.approx(expected, abs=0.01)


def test_snooze_leaves_the_due_list_without_counting_as_watered(
    client, auth_headers, add
):
    url = add(days_ago=8)
    before = client.get("/schedules/due", headers=auth_headers).json()
    assert len(before) == 1
    r = client.post(f"{url}/snooze", json={"days": 3}, headers=auth_headers).json()
    assert r["last_done_at"] == before[0]["last_done_at"]
    assert r["snoozed_until"] == r["next_due_at"]
    assert client.get("/schedules/due", headers=auth_headers).json() == []


def test_snooze_never_moves_a_task_earlier(client, auth_headers, add):
    url = add(days_ago=0, frequency_days=10)
    r = client.post(f"{url}/snooze", json={"days": 1}, headers=auth_headers).json()
    assert _days_from_now(r["next_due_at"]) == pytest.approx(10, abs=0.01)


@pytest.mark.parametrize("days", [0, -1, 31])
def test_snooze_rejects_silly_lengths(client, auth_headers, add, days):
    r = client.post(f"{add()}/snooze", json={"days": days}, headers=auth_headers)
    assert r.status_code == 422


def test_cannot_snooze_someone_elses_plant(client, db, add):
    from core.security import create_access_token
    from models.user import User

    url = add()
    other = User(name="Other", email="other@example.com", hashed_password="x")
    db.add(other)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(other.id)})}"}
    assert client.post(f"{url}/snooze", json={}, headers=headers).status_code == 404


def test_done_clears_the_snooze(client, auth_headers, add):
    url = add()
    client.post(f"{url}/snooze", json={}, headers=auth_headers)
    r = client.post(f"{url}/done", headers=auth_headers).json()
    assert r["snoozed_until"] is None
    assert _days_from_now(r["next_due_at"]) == pytest.approx(7, abs=0.01)


@pytest.fixture()
def run_reminders(db, test_user, monkeypatch):
    """Run the hourly job as if it were the user's reminder hour; returns the texts."""
    user_id = test_user.id  # the job closes the session, which detaches test_user
    db.add(
        PushSubscription(
            user_id=user_id, endpoint="https://push.test/1", p256dh="k", auth="a"
        )
    )
    db.commit()
    sent = []
    monkeypatch.setattr(
        "routes.notifications.send_push", lambda sub, title, body: sent.append(body)
    )
    monkeypatch.setattr(main, "SessionLocal", lambda: db)

    def _run():
        sent.clear()
        db.query(Setting).filter(Setting.key == "notifications_hour").delete()
        db.add(
            Setting(
                user_id=user_id,
                key="notifications_hour",
                value=str(datetime.utcnow().hour),
            )
        )
        db.commit()
        asyncio.run(main.send_due_notifications())
        return list(sent)

    return _run


def test_snoozed_task_stays_quiet_then_asks_to_check_the_soil(
    client, auth_headers, db, add, run_reminders
):
    url = add(days_ago=7, notify_days_before=3)
    assert run_reminders() == ["water your Fern"]
    client.post(f"{url}/snooze", json={"days": 2}, headers=auth_headers)
    # notify_days_before=3 would otherwise fire straight away.
    assert run_reminders() == []
    _age(db, 2)
    assert run_reminders() == ["check if Fern's soil is dry yet"]
