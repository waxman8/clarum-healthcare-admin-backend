import json
from datetime import date

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.constants import AuditAction, BenefitBucket, ClaimHoldReason, ClaimHoldResolution, ClaimStatus, ExGratiaCap, ExGratiaStatus, Role
from app.models.auth import AuditLog
from app.models.billing import BenefitBalance
from app.models.claims import ClaimHold
from tests.claim_helpers import make_claim, make_user_headers


@pytest_asyncio.fixture
async def claim(db_session, seed_member, seed_provider):
    return await make_claim(db_session, seed_member, seed_provider, status=ClaimStatus.REJECTED)


async def propose(client, headers, claim_id, amount=50000, reason="Compassionate grounds"):
    return await client.post(f"/api/v1/claims/{claim_id}/ex-gratia/propose", json={"amount_cents": amount, "reason": reason}, headers=headers)


async def approve(client, headers, oid):
    return await client.post(f"/api/v1/ex-gratia/{oid}/approve", headers=headers)


async def reject(client, headers, oid, reason="Not justified"):
    return await client.post(f"/api/v1/ex-gratia/{oid}/reject", json={"reason": reason}, headers=headers)


async def test_full_flow(client, db_session, claims_processor_headers, scheme_admin_headers, seed_scheme_admin_user, seed_member, claim):
    db_session.add(BenefitBalance(member_id=seed_member.id, scheme_id=seed_member.scheme_id, benefit_category=BenefitBucket.DAY_TO_DAY,
                                  benefit_year=2026, opening_balance_cents=100000, used_cents=20000))
    await db_session.commit()

    r = await propose(client, claims_processor_headers, claim.id)
    assert r.status_code == 200, r.text
    oid = r.json()["id"]
    assert r.json()["status"] == ExGratiaStatus.PROPOSED

    r = await approve(client, scheme_admin_headers, oid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == ExGratiaStatus.APPROVED
    assert r.json()["approved_by_user_id"] == seed_scheme_admin_user.id

    c = (await client.get(f"/api/v1/claims/{claim.id}", headers=scheme_admin_headers)).json()
    assert c["total_approved"] == 50000 and c["total_scheme_liability"] == 50000
    assert any(l["tariff_code"] == ExGratiaCap.TARIFF_CODE and l["approved_amount"] == 50000 for l in c["lines"])

    summary = (await client.get(f"/api/v1/claims/{claim.id}/ex-gratia", headers=claims_processor_headers)).json()
    assert summary["approved_cents"] == 50000 and summary["cap_cents"] == ExGratiaCap.DEFAULT_CENTS

    balances = {b.benefit_category: b for b in (await db_session.execute(select(BenefitBalance))).scalars()}
    assert balances[BenefitBucket.DAY_TO_DAY].used_cents == 20000
    assert balances[BenefitBucket.EX_GRATIA_POOL].used_cents == 50000

    audits = (await db_session.execute(select(AuditLog).where(AuditLog.entity_type == "claim", AuditLog.entity_id == claim.id).order_by(AuditLog.id))).scalars().all()
    assert [a.action for a in audits] == [AuditAction.EX_GRATIA_PROPOSE, AuditAction.EX_GRATIA_APPROVE]
    assert json.loads(audits[1].new_value)["amount_cents"] == 50000
    assert audits[1].reason == "Compassionate grounds"

    assert (await approve(client, scheme_admin_headers, oid)).status_code == 400

    second = (await propose(client, claims_processor_headers, claim.id, 1000)).json()["id"]
    assert (await approve(client, scheme_admin_headers, second)).status_code == 200
    await db_session.refresh(balances[BenefitBucket.EX_GRATIA_POOL])
    assert balances[BenefitBucket.EX_GRATIA_POOL].used_cents == 51000


async def test_self_approval_rejected(client, auth_headers, claim):
    oid = (await propose(client, auth_headers, claim.id)).json()["id"]
    assert (await approve(client, auth_headers, oid)).status_code == 400


async def test_cap(client, db_session, seed_scheme, claims_processor_headers, scheme_admin_headers, auth_headers, claim):
    oid = (await propose(client, claims_processor_headers, claim.id, ExGratiaCap.DEFAULT_CENTS + 1)).json()["id"]
    assert (await approve(client, scheme_admin_headers, oid)).status_code == 403
    assert (await approve(client, auth_headers, oid)).status_code == 200

    seed_scheme.ex_gratia_cap_cents = 100
    await db_session.commit()
    summary = (await client.get(f"/api/v1/claims/{claim.id}/ex-gratia", headers=scheme_admin_headers)).json()
    assert summary["cap_cents"] == 100


async def test_reject_requires_reason(client, claims_processor_headers, scheme_admin_headers, claim):
    oid = (await propose(client, claims_processor_headers, claim.id)).json()["id"]
    assert (await reject(client, scheme_admin_headers, oid, " ")).status_code == 400
    r = await reject(client, scheme_admin_headers, oid)
    assert r.status_code == 200 and r.json()["status"] == ExGratiaStatus.REJECTED
    assert r.json()["status_reason"] == "Not justified"
    assert (await propose(client, claims_processor_headers, claim.id)).status_code == 200


async def test_proposal_rules(client, db_session, claims_processor_headers, scheme_admin_headers, call_centre_headers, seed_member, seed_provider, claim):
    assert (await propose(client, scheme_admin_headers, claim.id)).status_code == 403
    assert (await propose(client, claims_processor_headers, claim.id, 0)).status_code == 422
    assert (await propose(client, claims_processor_headers, claim.id, reason="  ")).status_code == 400
    received = await make_claim(db_session, seed_member, seed_provider)
    assert (await propose(client, claims_processor_headers, received.id)).status_code == 400
    oid = (await propose(client, claims_processor_headers, claim.id)).json()["id"]
    assert (await propose(client, claims_processor_headers, claim.id)).status_code == 400
    assert (await approve(client, claims_processor_headers, oid)).status_code == 403
    assert (await reject(client, claims_processor_headers, oid)).status_code == 403
    assert (await client.get(f"/api/v1/claims/{claim.id}/ex-gratia", headers=call_centre_headers)).status_code == 403
    assert (await client.get("/api/v1/reports/ex-gratia?year=2026", headers=claims_processor_headers)).status_code == 403


async def test_held_claim_closes_hold(client, db_session, claims_processor_headers, scheme_admin_headers, seed_member, seed_provider):
    claim = await make_claim(db_session, seed_member, seed_provider)
    await client.post(f"/api/v1/claims/{claim.id}/hold", json={"reason": ClaimHoldReason.OTHER}, headers=claims_processor_headers)
    oid = (await propose(client, claims_processor_headers, claim.id)).json()["id"]
    assert (await approve(client, scheme_admin_headers, oid)).status_code == 200
    hold = (await db_session.execute(select(ClaimHold).where(ClaimHold.claim_id == claim.id))).scalar_one()
    assert hold.released_at is not None and hold.resolution == ClaimHoldResolution.EX_GRATIA
    c = (await client.get(f"/api/v1/claims/{claim.id}", headers=scheme_admin_headers)).json()
    assert c["status"] == ClaimStatus.PARTIAL


async def test_ineligible_at_approval(client, db_session, claims_processor_headers, scheme_admin_headers, claim):
    oid = (await propose(client, claims_processor_headers, claim.id)).json()["id"]
    claim.status = ClaimStatus.APPROVED
    await db_session.commit()
    assert (await approve(client, scheme_admin_headers, oid)).status_code == 400


async def test_report(client, claims_processor_headers, scheme_admin_headers, claim):
    oid = (await propose(client, claims_processor_headers, claim.id)).json()["id"]
    await approve(client, scheme_admin_headers, oid)
    year = date.today().year
    r = (await client.get(f"/api/v1/reports/ex-gratia?year={year}", headers=scheme_admin_headers)).json()
    assert r["total_cases"] == 1 and r["approved_cents"] == 50000
    assert r["cases"][0]["claim_number"] == claim.claim_number
    r = (await client.get(f"/api/v1/reports/ex-gratia?year={year - 1}", headers=scheme_admin_headers)).json()
    assert r["total_cases"] == 0


async def test_cross_scheme(client, db_session, claims_processor_headers, seed_other_scheme, claim):
    oid = (await propose(client, claims_processor_headers, claim.id)).json()["id"]
    other = await make_user_headers(db_session, seed_other_scheme.id, Role.SUPER_ADMIN)
    assert (await propose(client, other, claim.id)).status_code == 404
    assert (await client.get(f"/api/v1/claims/{claim.id}/ex-gratia", headers=other)).status_code == 404
    assert (await approve(client, other, oid)).status_code == 404
    assert (await reject(client, other, oid)).status_code == 404
    r = (await client.get(f"/api/v1/reports/ex-gratia?year={date.today().year}", headers=other)).json()
    assert r["total_cases"] == 0
