import pytest
import pytest_asyncio
from sqlalchemy import select

from app.auth.security import create_access_token
from app.constants import AuditAction, ClaimStatus, Role
from app.models.auth import AuditLog, User
from tests.claim_helpers import make_claim, make_user_headers


@pytest_asyncio.fixture
async def claim(db_session, seed_member, seed_provider):
    return await make_claim(db_session, seed_member, seed_provider, status=ClaimStatus.REJECTED)


async def call(client, headers, endpoint, claim_id):
    url = f"/api/v1/claims/{claim_id}/{endpoint}"
    if endpoint == "override":
        return await client.post(url, json={"reason": "Manual", "override_status": ClaimStatus.APPROVED}, headers=headers)
    return await client.get(url, headers=headers)


def token_headers(user, scheme_id=None):
    data = {"sub": str(user.id)}
    if scheme_id is not None:
        data["scheme_id"] = scheme_id
    return {"Authorization": f"Bearer {create_access_token(data)}"}


async def tpa_user(db):
    user = User(email="tpa@test.co.za", full_name="TPA", hashed_password="x", role=Role.SCHEME_ADMIN, scheme_id=None, is_active=True)
    db.add(user)
    await db.commit()
    return user


ENDPOINTS = ["override", "audit-trail", "rules"]


@pytest.mark.parametrize("endpoint", ENDPOINTS)
async def test_same_scheme_allowed(client, scheme_admin_headers, claim, endpoint):
    r = await call(client, scheme_admin_headers, endpoint, claim.id)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("endpoint", ENDPOINTS)
async def test_other_scheme_not_found(client, db_session, seed_other_scheme, claim, endpoint):
    other = await make_user_headers(db_session, seed_other_scheme.id)
    r = await call(client, other, endpoint, claim.id)
    assert r.status_code == 404
    await db_session.refresh(claim)
    assert claim.status == ClaimStatus.REJECTED


@pytest.mark.parametrize("endpoint", ENDPOINTS)
async def test_missing_claim_not_found(client, scheme_admin_headers, endpoint):
    assert (await call(client, scheme_admin_headers, endpoint, 999999)).status_code == 404


@pytest.mark.parametrize("endpoint", ENDPOINTS)
async def test_tpa_session_scheme_is_enforced(client, db_session, seed_scheme, seed_other_scheme, claim, endpoint):
    user = await tpa_user(db_session)
    assert (await call(client, token_headers(user, seed_other_scheme.id), endpoint, claim.id)).status_code == 404
    assert (await call(client, token_headers(user, seed_scheme.id), endpoint, claim.id)).status_code == 200


@pytest.mark.parametrize("endpoint", ENDPOINTS)
async def test_caller_without_scheme_matches_get_claim(client, db_session, claim, endpoint):
    headers = token_headers(await tpa_user(db_session))
    reference = await client.get(f"/api/v1/claims/{claim.id}", headers=headers)
    r = await call(client, headers, endpoint, claim.id)
    assert reference.status_code == 200
    assert r.status_code == reference.status_code


@pytest.mark.parametrize("with_session", [True, False])
async def test_override_audit_uses_claim_scheme(client, db_session, seed_scheme, claim, with_session):
    user = await tpa_user(db_session)
    headers = token_headers(user, seed_scheme.id if with_session else None)
    assert (await call(client, headers, "override", claim.id)).status_code == 200
    row = (await db_session.execute(select(AuditLog).where(AuditLog.action == AuditAction.OVERRIDE))).scalar_one()
    assert row.scheme_id == claim.scheme_id
    trail = (await call(client, headers, "audit-trail", claim.id)).json()
    assert [e["action"] for e in trail] == [AuditAction.OVERRIDE]
