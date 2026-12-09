async def test_first_run_setup_creates_admin(client):
    r = await client.get("/api/auth/setup-status")
    assert r.json() == {"needs_setup": True}
    r = await client.post("/api/auth/setup", json={"username": "Admin", "display_name": "Admin", "password": "admin-pass-1"})
    assert r.status_code == 201
    assert r.json()["role"] == "admin"
    assert r.json()["username"] == "admin"
    assert (await client.get("/api/auth/me")).status_code == 200
    assert (await client.get("/api/auth/setup-status")).json() == {"needs_setup": False}


async def test_setup_only_once(admin):
    r = await admin.post("/api/auth/setup", json={"username": "evil", "display_name": "x", "password": "password-1"})
    assert r.status_code == 409


async def test_login_logout(admin):
    await admin.post("/api/auth/logout")
    assert (await admin.get("/api/auth/me")).status_code == 401
    bad = await admin.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    assert bad.status_code == 401
    ok = await admin.post("/api/auth/login", json={"username": "ADMIN", "password": "admin-pass-1"})
    assert ok.status_code == 200
    assert (await admin.get("/api/auth/me")).json()["username"] == "admin"


async def test_unauthenticated_requests_rejected(client):
    for path in ("/api/users", "/api/modules", "/api/checklist/status"):
        assert (await client.get(path)).status_code in (401, 403), path


async def test_password_change(admin):
    r = await admin.post("/api/auth/password", json={"current_password": "nope", "new_password": "new-pass-123"})
    assert r.status_code == 400
    r = await admin.post("/api/auth/password", json={"current_password": "admin-pass-1", "new_password": "new-pass-123"})
    assert r.status_code == 204
    await admin.post("/api/auth/logout")
    assert (await admin.post("/api/auth/login", json={"username": "admin", "password": "new-pass-123"})).status_code == 200


async def test_cookie_secure_follows_https(app):
    import httpx

    body = {"username": "admin", "display_name": "Admin", "password": "admin-pass-1"}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://rv.example") as c:
        r = await c.post("/api/auth/setup", json=body)
        assert "secure" in r.headers["set-cookie"].lower()
    async with httpx.AsyncClient(transport=transport, base_url="http://rv.example") as c:
        r = await c.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-1"})
        assert "secure" not in r.headers["set-cookie"].lower()


async def test_sessions_slide_so_kiosks_stay_signed_in(admin):
    """Using a session extends it, so a wall tablet is never logged out while it is in use."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select, update

    from rvcc.core.models import UserSession
    from rvcc.db import db

    old = datetime.now(UTC) + timedelta(days=1)
    async with db.session() as s:
        await s.execute(update(UserSession).values(expires_at=old, last_seen_at=datetime.now(UTC) - timedelta(hours=1)))
        await s.commit()
    r = await admin.get("/api/auth/me")
    assert r.status_code == 200 and "rvcc_session" in r.headers.get("set-cookie", "")
    async with db.session() as s:
        expires = (await s.execute(select(UserSession.expires_at))).scalar_one()
    assert expires > old + timedelta(days=20)
