async def _create(admin, username, role="member"):
    r = await admin.post("/api/users", json={"username": username, "display_name": username.title(), "role": role, "password": "member-pass-1"})
    assert r.status_code == 201, r.text
    return r.json()


async def test_admin_manages_users(admin, make_client):
    member = await _create(admin, "kid1")
    other = await make_client("kid1", "member-pass-1")
    assert (await other.get("/api/users")).status_code == 200
    r = await other.post("/api/users", json={"username": "x", "display_name": "x", "password": "password-1"})
    assert r.status_code == 403
    r = await admin.patch(f"/api/users/{member['id']}", json={"version": member["version"], "role": "adult"})
    assert r.status_code == 200 and r.json()["role"] == "adult"


async def test_duplicate_username(admin):
    await _create(admin, "dup")
    r = await admin.post("/api/users", json={"username": "DUP", "display_name": "d", "password": "password-1"})
    assert r.status_code == 409


async def test_stale_version_rejected(admin):
    member = await _create(admin, "kid2")
    first = await admin.patch(f"/api/users/{member['id']}", json={"version": member["version"], "display_name": "A"})
    assert first.status_code == 200
    stale = await admin.patch(f"/api/users/{member['id']}", json={"version": member["version"], "display_name": "B"})
    assert stale.status_code == 409


async def test_cannot_remove_last_admin(admin):
    me = (await admin.get("/api/auth/me")).json()
    r = await admin.patch(f"/api/users/{me['id']}", json={"version": me["version"], "role": "adult"})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "last_admin"


async def test_deactivated_user_signed_out(admin, make_client):
    member = await _create(admin, "guest")
    other = await make_client("guest", "member-pass-1")
    await admin.patch(f"/api/users/{member['id']}", json={"version": member["version"], "is_active": False})
    assert (await other.get("/api/auth/me")).status_code == 401
