import pytest
import pytest_asyncio
from sqlalchemy import select

from app.constants import AuditAction, ClaimHoldReason, ClaimHoldResolution, ClaimStatus
from app.models.auth import AuditLog
from app.repositories.claim import ClaimRepository
from app.repositories.claim_hold import ClaimHoldRepository
from app.routers import claims as claims_router
from app.services.claim_hold_service import ClaimHoldService
from tests.claim_helpers import make_claim, make_user_headers


@pytest_asyncio.fixture
async def claim(db_session, seed_member, seed_provider):
    return await make_claim(db_session, seed_member, seed_provider)


@pytest.fixture
def queued(monkeypatch):
    calls = []
    real = claims_router._run_adjudication

    async def record(db, claim_id, user_id):
        calls.append((claim_id, user_id))
        return await real(db, claim_id, user_id)

    monkeypatch.setattr(claims_router, "_run_adjudication", record)
    return calls


async def hold(client, headers, claim_id, reason=ClaimHoldReason.MISSING_DOCS):
    return await client.post(f"/api/v1/claims/{claim_id}/hold", json={"reason": reason, "notes": "Need invoice"}, headers=headers)


async def release(client, headers, claim_id, **body):
    return await client.post(f"/api/v1/claims/{claim_id}/release", json=body, headers=headers)


async def status_of(client, headers, claim_id):
    return (await client.get(f"/api/v1/claims/{claim_id}", headers=headers)).json()["status"]


async def test_hold_and_release_proceed(client, db_session, claims_processor_headers, seed_claims_processor_user, claim, queued):
    h = claims_processor_headers
    r = await hold(client, h, claim.id)
    assert r.status_code == 200, r.text
    assert r.json()["held_by_user_id"] == seed_claims_processor_user.id
    assert r.json()["notes"] == "Need invoice"
    assert await status_of(client, h, claim.id) == ClaimStatus.HOLD

    r = await release(client, h, claim.id, action=ClaimHoldResolution.PROCEED, notes="Invoice received")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["resolution"] == ClaimHoldResolution.PROCEED
    assert body["release_notes"] == "Invoice received"
    assert body["released_at"]
    assert await status_of(client, h, claim.id) in {
        ClaimStatus.APPROVED, ClaimStatus.REJECTED, ClaimStatus.PARTIAL
    }
    assert queued == [(claim.id, seed_claims_processor_user.id)]

    holds = (await client.get(f"/api/v1/claims/{claim.id}/holds", headers=h)).json()
    assert len(holds) == 1

    actions = (await db_session.execute(
        select(AuditLog.action).where(AuditLog.entity_type == "claim", AuditLog.entity_id == claim.id).order_by(AuditLog.id)
    )).scalars().all()
    assert actions == [AuditAction.HOLD, AuditAction.RELEASE, AuditAction.ADJUDICATE]


async def test_release_reject_requires_reason(client, scheme_admin_headers, claim):
    h = scheme_admin_headers
    await hold(client, h, claim.id)
    r = await release(client, h, claim.id, action=ClaimHoldResolution.REJECT, reason="  ")
    assert r.status_code == 400
    assert await status_of(client, h, claim.id) == ClaimStatus.HOLD

    r = await release(client, h, claim.id, action=ClaimHoldResolution.REJECT, reason="Documents never supplied")
    assert r.status_code == 200, r.text
    assert r.json()["release_reason"] == "Documents never supplied"
    c = (await client.get(f"/api/v1/claims/{claim.id}", headers=h)).json()
    assert c["status"] == ClaimStatus.REJECTED
    assert c["lines"][0]["rejection_reason_text"] == "Documents never supplied"
    assert c["lines"][0]["rejection_reason_code"] == ClaimHoldResolution.REJECTION_CODE


async def test_illegal_transitions(client, db_session, scheme_admin_headers, claim, seed_member, seed_provider):
    h = scheme_admin_headers
    assert (await release(client, h, claim.id, action=ClaimHoldResolution.PROCEED)).status_code == 400
    assert (await hold(client, h, claim.id, reason="BORED")).status_code == 400
    assert (await hold(client, h, claim.id)).status_code == 200
    assert (await hold(client, h, claim.id)).status_code == 400
    assert (await release(client, h, claim.id, action="SHRUG")).status_code == 400
    r = await client.post(f"/api/v1/claims/{claim.id}/adjudicate", json={"approved_lines": []}, headers=h)
    assert r.status_code == 400

    approved = await make_claim(db_session, seed_member, seed_provider, status=ClaimStatus.APPROVED)
    assert (await hold(client, h, approved.id)).status_code == 400


async def test_hold_filters(client, db_session, scheme_admin_headers, claim, seed_member, seed_provider):
    h = scheme_admin_headers
    other = await make_claim(db_session, seed_member, seed_provider)
    done = await make_claim(db_session, seed_member, seed_provider)
    await hold(client, h, claim.id, ClaimHoldReason.MISSING_DOCS)
    await hold(client, h, other.id, ClaimHoldReason.FRAUD_SUSPECTED)
    await hold(client, h, done.id, ClaimHoldReason.MISSING_DOCS)
    await release(client, h, done.id, action=ClaimHoldResolution.REJECT, reason="nope")

    r = (await client.get("/api/v1/claims", params={"status": ClaimStatus.HOLD}, headers=h)).json()
    assert r["total"] == 2
    r = (await client.get("/api/v1/claims", params={"status": ClaimStatus.HOLD, "hold_reason": ClaimHoldReason.MISSING_DOCS}, headers=h)).json()
    assert r["total"] == 1 and [c["id"] for c in r["items"]] == [claim.id]
    r = await client.get("/api/v1/claims", params={"hold_reason": "BORED"}, headers=h)
    assert r.status_code == 400


async def test_hold_role_checks(client, call_centre_headers, claim):
    h = call_centre_headers
    assert (await hold(client, h, claim.id)).status_code == 403
    assert (await release(client, h, claim.id, action=ClaimHoldResolution.PROCEED)).status_code == 403
    assert (await client.get(f"/api/v1/claims/{claim.id}/holds", headers=h)).status_code == 403


async def test_hold_cross_scheme(client, db_session, scheme_admin_headers, seed_other_scheme, claim):
    await hold(client, scheme_admin_headers, claim.id)
    other = await make_user_headers(db_session, seed_other_scheme.id)
    assert (await hold(client, other, claim.id)).status_code == 404
    assert (await release(client, other, claim.id, action=ClaimHoldResolution.PROCEED)).status_code == 404
    assert (await client.get(f"/api/v1/claims/{claim.id}/holds", headers=other)).status_code == 404
    r = (await client.get("/api/v1/claims", params={"hold_reason": ClaimHoldReason.MISSING_DOCS}, headers=other)).json()
    assert r["total"] == 0


async def test_system_hold(db_session, claim):
    service = ClaimHoldService(ClaimHoldRepository(db_session), ClaimRepository(db_session))
    c = await service.get_claim(claim.id, claim.scheme_id)
    rec = await service.hold(c, ClaimHoldReason.DUPLICATE_SUSPECTED, "auto", None)
    assert rec.held_by_user_id is None
    assert c.status == ClaimStatus.HOLD


async def override(client, headers, claim_id, status=ClaimStatus.APPROVED):
    return await client.post(f"/api/v1/claims/{claim_id}/override", json={"reason": "Manual", "override_status": status}, headers=headers)


async def test_override_blocked_on_held_claim(client, scheme_admin_headers, claim):
    h = scheme_admin_headers
    await hold(client, h, claim.id)
    r = await override(client, h, claim.id)
    assert r.status_code == 400
    assert "Release it" in r.json()["detail"]
    assert await status_of(client, h, claim.id) == ClaimStatus.HOLD
    holds = (await client.get(f"/api/v1/claims/{claim.id}/holds", headers=h)).json()
    assert holds[0]["released_at"] is None

    assert (await release(client, h, claim.id, action=ClaimHoldResolution.REJECT, reason="nope")).status_code == 200
    r = await override(client, h, claim.id)
    assert r.status_code == 200 and r.json()["status"] == ClaimStatus.APPROVED


async def test_override_cannot_set_hold(client, scheme_admin_headers, claim):
    r = await override(client, scheme_admin_headers, claim.id, ClaimStatus.HOLD)
    assert r.status_code == 400
    assert await status_of(client, scheme_admin_headers, claim.id) == ClaimStatus.RECEIVED
