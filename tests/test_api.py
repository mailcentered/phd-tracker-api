"""Tests for the PhD Tracker API: auth, RBAC, sources, positions, state."""
import json
import pytest
from datetime import date

from app.create_app import create_app
from app.models.models import (
    db, User, Source, Position, PositionState,
    ROLE_SUPERUSER, ROLE_USER, SOURCE_SCOPE_GLOBAL, SOURCE_SCOPE_USER,
    url_hash,
)


class TestConfig:
    TESTING = True
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_ENABLED = False


@pytest.fixture
def app():
    application = create_app(TestConfig)
    with application.app_context():
        yield application
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def register(client, email, password, name=""):
    return client.post("/api/auth/register", json={
        "email": email, "password": password, "name": name,
    })

def login(client, email, password):
    return client.post("/api/auth/login", json={
        "email": email, "password": password,
    })

def seed_position(app, topic="Test PhD", url="https://example.com/phd1",
                   source_id=None, deadline=None):
    with app.app_context():
        uid = url_hash(url)
        pos = Position.query.filter_by(uid=uid).first()
        if not pos:
            pos = Position(
                uid=uid, topic=topic, url=url,
                source_id=source_id or Source.query.first().id,
                source_name="TestSource",
                deadline=deadline or date(2026, 12, 1),
                university="Test Uni", country="UK",
                chance=80, requires="SOP, CV",
                remarks="Test position", prof_email="test@uni.ac.uk",
            )
            db.session.add(pos)
            db.session.commit()
        return uid


# ===========================================================================
# AUTH
# ===========================================================================

class TestAuth:
    def test_first_user_becomes_superuser(self, client):
        r = register(client, "admin@test.com", "password123", "Admin")
        assert r.status_code == 201
        data = r.get_json()
        assert data["role"] == ROLE_SUPERUSER
        assert data["email"] == "admin@test.com"

    def test_second_user_is_regular(self, client):
        register(client, "admin@test.com", "password123")
        client.post("/api/auth/logout")
        r = register(client, "user@test.com", "password123")
        assert r.status_code == 201
        assert r.get_json()["role"] == ROLE_USER

    def test_duplicate_email_rejected(self, client):
        register(client, "admin@test.com", "password123")
        client.post("/api/auth/logout")
        r = register(client, "admin@test.com", "password123")
        assert r.status_code == 409

    def test_short_password_rejected(self, client):
        r = register(client, "admin@test.com", "short")
        assert r.status_code == 400

    def test_login_success(self, client):
        register(client, "admin@test.com", "password123")
        client.post("/api/auth/logout")
        r = login(client, "admin@test.com", "password123")
        assert r.status_code == 200
        assert r.get_json()["email"] == "admin@test.com"

    def test_login_wrong_password(self, client):
        register(client, "admin@test.com", "password123")
        client.post("/api/auth/logout")
        r = login(client, "admin@test.com", "wrongpass")
        assert r.status_code == 401

    def test_me_when_logged_in(self, client):
        register(client, "admin@test.com", "password123")
        r = client.get("/api/auth/me")
        assert r.status_code == 200
        assert r.get_json()["email"] == "admin@test.com"

    def test_me_when_not_logged_in(self, client):
        r = client.get("/api/auth/me")
        assert r.status_code == 401

    def test_logout(self, client):
        register(client, "admin@test.com", "password123")
        r = client.post("/api/auth/logout")
        assert r.status_code == 200
        r = client.get("/api/auth/me")
        assert r.status_code == 401


# ===========================================================================
# SOURCES
# ===========================================================================

class TestSources:
    def test_global_sources_seeded(self, client):
        register(client, "admin@test.com", "password123")
        r = client.get("/api/sources")
        assert r.status_code == 200
        sources = r.get_json()
        names = [s["name"] for s in sources]
        assert "FindAPhD" in names
        assert "jobs.ac.uk" in names
        assert len(sources) >= 10

    def test_superuser_can_create_global_source(self, client):
        register(client, "admin@test.com", "password123")
        r = client.post("/api/sources", json={
            "name": "NewGlobal", "base_url": "https://newglobal.com",
            "adapter": "rss", "scope": "global",
        })
        assert r.status_code == 201
        assert r.get_json()["scope"] == "global"

    def test_regular_user_cannot_create_global_source(self, client):
        register(client, "admin@test.com", "password123")
        client.post("/api/auth/logout")
        register(client, "user@test.com", "password123")
        r = client.post("/api/sources", json={
            "name": "Sneaky", "base_url": "https://sneaky.com",
            "scope": "global",
        })
        assert r.status_code == 403

    def test_user_can_create_own_source(self, client):
        register(client, "admin@test.com", "password123")
        client.post("/api/auth/logout")
        register(client, "user@test.com", "password123")
        r = client.post("/api/sources", json={
            "name": "MyUni", "base_url": "https://myuni.edu/phds",
            "scope": "user",
        })
        assert r.status_code == 201
        data = r.get_json()
        assert data["scope"] == "user"
        assert data["user_id"] is not None

    def test_user_sees_global_and_own_sources(self, client, app):
        register(client, "admin@test.com", "password123")
        client.post("/api/auth/logout")
        register(client, "user@test.com", "password123")
        client.post("/api/sources", json={
            "name": "MySource", "base_url": "https://mine.com", "scope": "user",
        })
        r = client.get("/api/sources")
        sources = r.get_json()
        scopes = {s["scope"] for s in sources}
        assert "global" in scopes
        assert "user" in scopes

    def test_user_cannot_edit_global_source(self, client):
        register(client, "admin@test.com", "password123")
        r = client.get("/api/sources")
        global_id = [s for s in r.get_json() if s["scope"] == "global"][0]["id"]
        client.post("/api/auth/logout")
        register(client, "user@test.com", "password123")
        r = client.patch(f"/api/sources/{global_id}", json={"name": "Hacked"})
        assert r.status_code == 403

    def test_superuser_can_edit_global_source(self, client):
        register(client, "admin@test.com", "password123")
        r = client.get("/api/sources")
        global_id = [s for s in r.get_json() if s["scope"] == "global"][0]["id"]
        r = client.patch(f"/api/sources/{global_id}", json={"note": "Updated"})
        assert r.status_code == 200
        assert r.get_json()["note"] == "Updated"

    def test_user_can_delete_own_source(self, client):
        register(client, "admin@test.com", "password123")
        client.post("/api/auth/logout")
        register(client, "user@test.com", "password123")
        r = client.post("/api/sources", json={
            "name": "Temp", "base_url": "https://temp.com", "scope": "user",
        })
        src_id = r.get_json()["id"]
        r = client.delete(f"/api/sources/{src_id}")
        assert r.status_code == 200

    def test_user_cannot_delete_global_source(self, client):
        register(client, "admin@test.com", "password123")
        r = client.get("/api/sources")
        global_id = [s for s in r.get_json() if s["scope"] == "global"][0]["id"]
        client.post("/api/auth/logout")
        register(client, "user@test.com", "password123")
        r = client.delete(f"/api/sources/{global_id}")
        assert r.status_code == 403


# ===========================================================================
# POSITIONS
# ===========================================================================

class TestPositions:
    def test_list_positions_empty(self, client):
        register(client, "admin@test.com", "password123")
        r = client.get("/api/positions")
        assert r.status_code == 200
        assert r.get_json() == []

    def test_list_positions_with_data(self, client, app):
        register(client, "admin@test.com", "password123")
        uid = seed_position(app)
        r = client.get("/api/positions")
        data = r.get_json()
        assert len(data) == 1
        assert data[0]["uid"] == uid
        assert data[0]["status"] == "none"  # default

    def test_update_status(self, client, app):
        register(client, "admin@test.com", "password123")
        uid = seed_position(app)
        r = client.patch(f"/api/positions/{uid}/state", json={"status": "applied"})
        assert r.status_code == 200
        assert r.get_json()["status"] == "applied"

    def test_invalid_status_ignored(self, client, app):
        register(client, "admin@test.com", "password123")
        uid = seed_position(app)
        r = client.patch(f"/api/positions/{uid}/state", json={"status": "invalid"})
        assert r.status_code == 200
        assert r.get_json()["status"] == "none"  # unchanged

    def test_update_notes(self, client, app):
        register(client, "admin@test.com", "password123")
        uid = seed_position(app)
        r = client.patch(f"/api/positions/{uid}/state", json={
            "notes": "EU students only, skip",
        })
        assert r.status_code == 200
        assert r.get_json()["notes"] == "EU students only, skip"

    def test_update_docs_done(self, client, app):
        register(client, "admin@test.com", "password123")
        uid = seed_position(app)
        r = client.patch(f"/api/positions/{uid}/state", json={
            "docsDone": {"SOP": True, "CV": True},
        })
        assert r.status_code == 200
        assert r.get_json()["docsDone"] == {"SOP": True, "CV": True}

    def test_update_prof_email_override(self, client, app):
        register(client, "admin@test.com", "password123")
        uid = seed_position(app)
        r = client.patch(f"/api/positions/{uid}/state", json={
            "profEmail": "new@uni.ac.uk, co-sup@uni.ac.uk",
        })
        assert r.status_code == 200
        assert "new@uni.ac.uk" in r.get_json()["profEmail"]

    def test_issue_flag(self, client, app):
        register(client, "admin@test.com", "password123")
        uid = seed_position(app)
        r = client.patch(f"/api/positions/{uid}/state", json={"hasIssue": True})
        assert r.status_code == 200
        assert r.get_json()["hasIssue"] is True

    def test_archive_and_restore(self, client, app):
        register(client, "admin@test.com", "password123")
        uid = seed_position(app)
        client.patch(f"/api/positions/{uid}/state", json={"isArchived": True})
        r = client.get(f"/api/positions/{uid}/state")
        # check via list
        r = client.get("/api/positions")
        found = [p for p in r.get_json() if p["uid"] == uid]
        assert len(found) == 1
        assert found[0]["isArchived"] is True

    def test_bulk_archive(self, client, app):
        register(client, "admin@test.com", "password123")
        uid1 = seed_position(app, topic="A", url="https://example.com/a")
        uid2 = seed_position(app, topic="B", url="https://example.com/b")
        r = client.patch("/api/positions/bulk-state", json={
            "uids": [uid1, uid2], "action": "archive",
        })
        assert r.status_code == 200
        assert r.get_json()["affected"] == 2

    def test_bulk_restore(self, client, app):
        register(client, "admin@test.com", "password123")
        uid1 = seed_position(app, topic="A", url="https://example.com/a")
        client.patch("/api/positions/bulk-state", json={
            "uids": [uid1], "action": "delete",
        })
        r = client.patch("/api/positions/bulk-state", json={
            "uids": [uid1], "action": "restore",
        })
        assert r.status_code == 200

    def test_summary(self, client, app):
        register(client, "admin@test.com", "password123")
        uid1 = seed_position(app, topic="A", url="https://example.com/a")
        uid2 = seed_position(app, topic="B", url="https://example.com/b")
        uid3 = seed_position(app, topic="C", url="https://example.com/c")
        client.patch(f"/api/positions/{uid1}/state", json={"status": "applied"})
        client.patch(f"/api/positions/{uid2}/state", json={"status": "offer"})
        client.patch(f"/api/positions/{uid3}/state", json={"status": "rejected"})
        r = client.get("/api/positions/summary")
        s = r.get_json()
        assert s["total"] == 3
        assert s["applied"] == 1
        assert s["offer"] == 1
        assert s["rejected"] == 1
        assert s["notApplied"] == 0
        assert s["decided"] == 2
        assert s["successRate"] == 50  # 1 offer / 2 decided


# ===========================================================================
# USER ISOLATION
# ===========================================================================

class TestUserIsolation:
    def test_users_dont_see_each_others_state(self, client, app):
        # Admin sets a status
        register(client, "admin@test.com", "password123")
        uid = seed_position(app)
        client.patch(f"/api/positions/{uid}/state", json={"status": "applied"})
        client.post("/api/auth/logout")

        # Regular user sees default state
        register(client, "user@test.com", "password123")
        r = client.get("/api/positions")
        pos = [p for p in r.get_json() if p["uid"] == uid]
        assert len(pos) == 1
        assert pos[0]["status"] == "none"  # not "applied"

    def test_users_dont_see_each_others_sources(self, client, app):
        register(client, "admin@test.com", "password123")
        client.post("/api/auth/logout")

        register(client, "user1@test.com", "password123")
        client.post("/api/sources", json={
            "name": "User1Only", "base_url": "https://user1.com", "scope": "user",
        })
        client.post("/api/auth/logout")

        register(client, "user2@test.com", "password123")
        r = client.get("/api/sources")
        names = [s["name"] for s in r.get_json()]
        assert "User1Only" not in names
