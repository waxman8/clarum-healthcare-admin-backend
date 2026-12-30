import logging
import pytest
import pytest_asyncio
from fastapi.background import BackgroundTasks
from sqlalchemy import select, text

from app.constants import AuditAction, ClaimHoldReason, ClaimHoldResolution, ClaimStatus
from app.models.auth import AuditLog
from app.models.billing import BenefitBalance, ClaimAdjudicationLog
from app.models.claims import Claim, ClaimHold, ClaimLine
from app.models.reference import ICD10Code, TariffCode
from app.routers import claims as claims_router
from app.schemas.claim_holds import ClaimHoldRead
from app.schemas.claims import ClaimResponse
from tests.claim_helpers import make_claim, make_user_headers

FINAL = {ClaimStatus.APPROVED, ClaimStatus.REJECTED, ClaimStatus.PARTIAL}


@pytest_asyncio.fixture(autouse=True)
async def reference_data(db_session):
    db_session.add_all([
        TariffCode(code="0190", description="GP consultation", nhrpl_rate=45000),
        ICD10Code(code="J06.9", description="Acute upper respiratory infection", is_pmb=False),
    ])
    await db_session.commit()


@pytest.fixture(autouse=True)
def no_background_tasks(monkeypatch):
    scheduled = []

    def record(self, func, *args, **kwargs):
        scheduled.append(func)

    monkeypatch.setattr(BackgroundTasks, "add_task", record)
    yield scheduled
    assert scheduled == []


@pytest.fixture
def payload(seed_scheme, seed_member, seed_provider):
    return {
        "scheme_id": seed_scheme.id,
        "member_id": seed_member.id,
        "provider_id": seed_provider.id,
        "date_of_service_from": "2026-03-01",
        "date_of_service_to": "2026-03-01",
        "claim_type": "medical",
        "lines": [{"tariff_code": "0190", "icd10_code": "J06.9", "billed_amount": 50000}],
    }


async def snapshot(db, claim_id):
    db.expire_all()
    claim = (await db.execute(select(Claim).where(Claim.id == claim_id))).scalar_one()
    lines = (await db.execute(
        select(ClaimLine).where(ClaimLine.claim_id == claim_id).order_by(ClaimLine.id)
    )).scalars().all()
    logs = (await db.execute(
        select(ClaimAdjudicationLog).where(ClaimAdjudicationLog.claim_id == claim_id)
    )).scalars().all()
    audits = (await db.execute(
        select(AuditLog).where(
            AuditLog.entity_type == "claim",
            AuditLog.entity_id == claim_id,
            AuditLog.action == AuditAction.ADJUDICATE,
        )
    )).scalars().all()
    balances = (await db.execute(select(BenefitBalance))).scalars().all()
    data = {
        "status": claim.status,
        "total_approved": claim.total_approved,
        "member_liability": claim.total_member_liability,
        "scheme_liability": claim.total_scheme_liability,
        "adjudicated_by": claim.adjudicated_by,
        "adjudicated_at": claim.adjudicated_at,
        "lines": [(l.tariff_code, l.billed_amount, l.approved_amount, l.member_liability,
                   l.benefit_bucket, l.rejection_reason_code) for l in lines],
        "logs": len(logs),
        "audits": [(a.user_id, a.scheme_id) for a in audits],
        "balances": sorted((b.id, b.used_cents) for b in balances),
    }
    await db.commit()
    return data


async def test_create_adjudicates_before_response(
    client, db_session, claims_processor_headers, seed_claims_processor_user, payload
):
    user_id = seed_claims_processor_user.id
    r = await client.post("/api/v1/claims", json=payload, headers=claims_processor_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == set(ClaimResponse.model_fields)
    assert body["status"] in FINAL
    assert body["adjudicated_at"] is not None

    saved = await snapshot(db_session, body["id"])
    assert saved["status"] == body["status"]
    assert saved["logs"] > 0
    assert saved["audits"] == [(user_id, payload["scheme_id"])]

    fetched = await client.get(f"/api/v1/claims/{body['id']}", headers=claims_processor_headers)
    assert fetched.json() == body


async def test_created_duplicate_stays_on_hold_until_release(
    client, db_session, claims_processor_headers, payload
):
    h = claims_processor_headers
    first = await client.post("/api/v1/claims", json=payload, headers=h)
    assert first.status_code == 200
    # Ensure the first claim remains eligible as a duplicate match.
    db_session.expire_all()
    original = await db_session.get(Claim, first.json()["id"])
    original.status = ClaimStatus.APPROVED
    await db_session.commit()

    second = await client.post("/api/v1/claims", json=payload, headers=h)
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["status"] == ClaimStatus.HOLD
    saved = await snapshot(db_session, body["id"])
    assert saved["logs"] == 0 and saved["audits"] == []

    blocked = await client.post(
        f"/api/v1/claims/{body['id']}/adjudicate", json={"approved_lines": []}, headers=h
    )
    assert blocked.status_code == 400

    r = await client.post(
        f"/api/v1/claims/{body['id']}/release",
        json={"action": ClaimHoldResolution.PROCEED, "notes": "Not a duplicate"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert set(r.json()) == set(ClaimHoldRead.model_fields)
    assert r.json()["resolution"] == ClaimHoldResolution.PROCEED
    saved = await snapshot(db_session, body["id"])
    assert saved["status"] in FINAL
    assert saved["logs"] > 0
    assert len(saved["audits"]) == 1


@pytest.mark.parametrize("initial", [ClaimStatus.RECEIVED, ClaimStatus.IN_ADJUDICATION])
async def test_adjudicate_and_retry_complete_before_response(
    client, db_session, claims_processor_headers, seed_member, seed_provider, initial
):
    h = claims_processor_headers
    claim = await make_claim(db_session, seed_member, seed_provider, status=initial)
    cid = claim.id
    r = await client.post(f"/api/v1/claims/{cid}/adjudicate", json={"approved_lines": []}, headers=h)
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"claim_id", "status", "message"}
    assert r.json()["claim_id"] == cid
    assert r.json()["status"] in FINAL
    before = await snapshot(db_session, cid)
    assert before["status"] == r.json()["status"]
    assert len(before["audits"]) == 1

    again = await client.post(f"/api/v1/claims/{cid}/adjudicate", json={"approved_lines": []}, headers=h)
    assert again.status_code == 400
    assert await snapshot(db_session, cid) == before


def inject_failure(monkeypatch, member_id, scheme_id, failure="runtime"):
    real = claims_router.run_full_adjudication

    async def failing(db, claim, persist_logs=True):
        cid = claim.id
        await real(db=db, claim=claim, persist_logs=persist_logs)
        claim.total_approved = 123
        for line in claim.lines:
            line.approved_amount = 123
        db.add(BenefitBalance(
            member_id=member_id, scheme_id=scheme_id,
            benefit_category="TEST_FAILURE", benefit_year=2026,
            opening_balance_cents=0, used_cents=123,
        ))
        await db.flush()
        if failure == "database":
            await db.execute(text("INSERT INTO claim_lines (id) VALUES (NULL)"))
        raise RuntimeError(f"simulated adjudication failure for {cid}")

    monkeypatch.setattr(claims_router, "run_full_adjudication", failing)
    return real


@pytest.mark.parametrize("flow", ["create", "retry", "release"])
@pytest.mark.parametrize("failure", ["runtime", "database"])
async def test_failure_rolls_back_and_claim_can_be_retried(
    client, db_session, claims_processor_headers, seed_member, payload,
    monkeypatch, caplog, flow, failure,
):
    h = claims_processor_headers
    member_id, scheme_id = payload["member_id"], payload["scheme_id"]

    cid = None
    before = None
    if flow != "create":
        created = await make_claim_from_payload(db_session, payload)
        cid = created
        if flow == "release":
            held = await client.post(
                f"/api/v1/claims/{cid}/hold",
                json={"reason": ClaimHoldReason.MISSING_DOCS}, headers=h,
            )
            assert held.status_code == 200, held.text
        else:
            c = await db_session.get(Claim, cid)
            await db_session.refresh(c)
            c.status = ClaimStatus.IN_ADJUDICATION
            await db_session.commit()
        before = await snapshot(db_session, cid)

    real = inject_failure(monkeypatch, member_id, scheme_id, failure)
    with caplog.at_level(logging.ERROR, logger="app.claims"):
        if flow == "create":
            r = await client.post("/api/v1/claims", json=payload, headers=h)
            assert r.status_code == 200, r.text
            cid = r.json()["id"]
            assert r.json()["status"] == ClaimStatus.RECEIVED
        elif flow == "retry":
            r = await client.post(f"/api/v1/claims/{cid}/adjudicate", json={"approved_lines": []}, headers=h)
            assert r.status_code == 200, r.text
            assert r.json()["status"] == ClaimStatus.RECEIVED
        else:
            r = await client.post(
                f"/api/v1/claims/{cid}/release",
                json={"action": ClaimHoldResolution.PROCEED}, headers=h,
            )
            assert r.status_code == 200, r.text
            assert r.json()["resolution"] == ClaimHoldResolution.PROCEED

    assert f"Adjudication failed for claim {cid}" in caplog.text
    assert "simulated adjudication failure" not in r.text

    failed = await snapshot(db_session, cid)
    assert failed["status"] == ClaimStatus.RECEIVED
    assert failed["total_approved"] == 0
    assert failed["member_liability"] == 0
    assert failed["scheme_liability"] == 0
    assert failed["adjudicated_by"] is None
    assert failed["adjudicated_at"] is None
    assert failed["logs"] == 0
    assert failed["audits"] == []
    assert failed["balances"] == []
    assert len(failed["lines"]) == 1
    assert failed["lines"][0][0:3] == ("0190", 50000, 0)
    if before is not None:
        assert failed["lines"] == before["lines"]

    if flow == "release":
        holds = (await db_session.execute(select(ClaimHold).where(ClaimHold.claim_id == cid))).scalars().all()
        assert len(holds) == 1
        assert holds[0].resolution == ClaimHoldResolution.PROCEED
        await db_session.commit()

    fetched = await client.get(f"/api/v1/claims/{cid}", headers=h)
    assert fetched.status_code == 200
    assert fetched.json()["status"] == ClaimStatus.RECEIVED

    monkeypatch.setattr(claims_router, "run_full_adjudication", real)
    retry = await client.post(f"/api/v1/claims/{cid}/adjudicate", json={"approved_lines": []}, headers=h)
    assert retry.status_code == 200, retry.text
    assert retry.json()["status"] in FINAL
    retried = await snapshot(db_session, cid)
    assert retried["status"] == retry.json()["status"]
    assert retried["logs"] > 0
    assert len(retried["audits"]) == 1


async def make_claim_from_payload(db, payload):
    from types import SimpleNamespace
    member = SimpleNamespace(id=payload["member_id"], scheme_id=payload["scheme_id"])
    provider = SimpleNamespace(id=payload["provider_id"])
    claim = await make_claim(db, member, provider, icd10="J06.9")
    return claim.id


async def test_create_by_role_without_adjudication_permission_does_not_adjudicate(
    client, db_session, payload
):
    from app.constants import Role
    headers = await make_user_headers(db_session, payload["scheme_id"], role=Role.CALL_CENTRE_AGENT)
    r = await client.post("/api/v1/claims", json=payload, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == ClaimStatus.RECEIVED
    saved = await snapshot(db_session, r.json()["id"])
    assert saved["logs"] == 0 and saved["audits"] == []


async def test_retry_denied_for_other_scheme_and_role(
    client, db_session, call_centre_headers, seed_member, seed_provider, seed_other_scheme
):
    cid = (await make_claim(db_session, seed_member, seed_provider)).id
    other = await make_user_headers(db_session, seed_other_scheme.id)
    url = f"/api/v1/claims/{cid}/adjudicate"
    assert (await client.post(url, json={"approved_lines": []}, headers=other)).status_code == 404
    assert (await client.post(url, json={"approved_lines": []}, headers=call_centre_headers)).status_code == 403
    assert (await snapshot(db_session, cid))["status"] == ClaimStatus.RECEIVED
