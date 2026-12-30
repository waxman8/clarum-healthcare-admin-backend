import re
from datetime import date

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import func, select

from app.constants import ClaimSource, ClaimStatus, Role
from app.models.auth import Scheme, User
from app.models.claims import Claim
from app.models.reference import ICD10Code, TariffCode
from app.schemas.claims import ClaimCreate, ClaimResponse
from app.services.claim_ingest_service import ClaimIngestService


@pytest_asyncio.fixture
async def reference_data(db_session):
    db_session.add_all([
        TariffCode(code="0190", description="GP consultation", nhrpl_rate=45000),
        ICD10Code(code="J45.9", description="Asthma, unspecified", is_pmb=True),
        ICD10Code(code="J06.9", description="Acute upper respiratory infection", is_pmb=False),
    ])
    await db_session.commit()


@pytest.fixture
def make_payload(seed_scheme, seed_member, seed_provider):
    def _make(**overrides) -> ClaimCreate:
        data = {
            "scheme_id": seed_scheme.id,
            "member_id": seed_member.id,
            "provider_id": seed_provider.id,
            "date_of_service_from": date(2026, 3, 1),
            "date_of_service_to": date(2026, 3, 1),
            "claim_type": "medical",
            "lines": [
                {"tariff_code": "0190", "icd10_code": "J06.9", "billed_amount": 50000},
                {"tariff_code": "UNKNOWN", "billed_amount": 10000, "quantity": 2},
            ],
        }
        data.update(overrides)
        return ClaimCreate(**data)
    return _make


async def test_ingest_happy_path(db_session, seed_scheme_admin_user, reference_data, make_payload):
    service = ClaimIngestService()
    claim = await service.ingest(make_payload(), seed_scheme_admin_user, ClaimSource.API_MANUAL, db_session)

    assert re.fullmatch(r"CLM-\d{6}-000001", claim.claim_number)
    assert claim.status == ClaimStatus.RECEIVED
    assert claim.source == ClaimSource.API_MANUAL
    assert claim.total_billed == 60000
    assert claim.date_received == date.today()
    assert claim.is_pmb is False
    assert len(claim.lines) == 2
    assert claim.member is not None and claim.provider is not None

    second = await service.ingest(make_payload(date_of_service_from=date(2026, 3, 2), date_of_service_to=date(2026, 3, 2)),
                                  seed_scheme_admin_user, ClaimSource.SWITCH_BATCH, db_session)
    assert second.claim_number.endswith("-000002")
    assert second.source == ClaimSource.SWITCH_BATCH


async def test_ingest_flags_pmb(db_session, seed_scheme_admin_user, reference_data, make_payload):
    payload = make_payload(lines=[
        {"tariff_code": "0190", "icd10_code": "J06.9", "billed_amount": 100},
        {"tariff_code": "0190", "icd10_code": "J45.9", "billed_amount": 200},
    ])
    claim = await ClaimIngestService().ingest(payload, seed_scheme_admin_user, ClaimSource.API_MANUAL, db_session)

    assert claim.is_pmb is True
    flags = {line.icd10_code: line.is_pmb_line for line in claim.lines}
    assert flags == {"J06.9": False, "J45.9": True}


async def test_ingest_looks_up_nhrpl_rate(db_session, seed_scheme_admin_user, reference_data, make_payload):
    claim = await ClaimIngestService().ingest(make_payload(), seed_scheme_admin_user, ClaimSource.API_MANUAL, db_session)

    rates = {line.tariff_code: line.nhrpl_rate for line in claim.lines}
    assert rates == {"0190": 45000, "UNKNOWN": None}


async def test_claim_source_defaults_to_api_manual(db_session, seed_scheme, seed_member, seed_provider):
    claim = Claim(
        claim_number="CLM-202603-999999",
        scheme_id=seed_scheme.id,
        member_id=seed_member.id,
        provider_id=seed_provider.id,
        date_of_service_from=date(2026, 3, 1),
        date_of_service_to=date(2026, 3, 1),
        date_received=date(2026, 3, 1),
        claim_type="medical",
    )
    db_session.add(claim)
    await db_session.flush()
    assert claim.source == ClaimSource.API_MANUAL


async def test_ingest_rejects_other_scheme(db_session, seed_scheme_admin_user, make_payload):
    other = Scheme(name="Other", code="OTHER", registration_number="OTHER-001", is_active=True)
    db_session.add(other)
    await db_session.commit()

    with pytest.raises(HTTPException) as exc:
        await ClaimIngestService().ingest(
            make_payload(scheme_id=other.id), seed_scheme_admin_user, ClaimSource.API_MANUAL, db_session
        )
    assert exc.value.status_code == 404
    assert (await db_session.execute(select(func.count(Claim.id)))).scalar() == 0


async def test_ingest_uses_session_scheme(db_session, seed_scheme_admin_user, seed_scheme, make_payload):
    seed_scheme_admin_user._session_scheme_id = seed_scheme.id + 100
    with pytest.raises(HTTPException) as exc:
        await ClaimIngestService().ingest(make_payload(), seed_scheme_admin_user, ClaimSource.API_MANUAL, db_session)
    assert exc.value.status_code == 404


async def test_ingest_unscoped_super_admin(db_session, seed_scheme, make_payload):
    admin = User(email="root@test.co.za", full_name="Root", hashed_password="x", role=Role.SUPER_ADMIN, scheme_id=None)
    claim = await ClaimIngestService().ingest(make_payload(), admin, ClaimSource.API_MANUAL, db_session)
    assert claim.scheme_id == seed_scheme.id


async def test_ingest_rejects_unknown_source(db_session, seed_scheme_admin_user, make_payload):
    with pytest.raises(HTTPException) as exc:
        await ClaimIngestService().ingest(make_payload(), seed_scheme_admin_user, "FAX", db_session)
    assert exc.value.status_code == 400


async def test_create_claim_endpoint_round_trip(client, db_session, scheme_admin_headers, reference_data, make_payload):
    body = make_payload().model_dump(mode="json")
    resp = await client.post("/api/v1/claims", json=body, headers=scheme_admin_headers)
    assert resp.status_code == 200, resp.text
    created = resp.json()

    assert set(created) == set(ClaimResponse.model_fields)
    assert "source" not in created
    assert created["status"] in {
        ClaimStatus.APPROVED, ClaimStatus.REJECTED, ClaimStatus.PARTIAL
    }
    assert created["total_billed"] == 60000
    assert len(created["lines"]) == 2
    assert created["member"]["id"] == body["member_id"]

    fetched = await client.get(f"/api/v1/claims/{created['id']}", headers=scheme_admin_headers)
    assert fetched.status_code == 200
    assert fetched.json()["claim_number"] == created["claim_number"]

    stored = await db_session.get(Claim, created["id"])
    assert stored.source == ClaimSource.API_MANUAL


async def test_create_claim_endpoint_cross_scheme(client, scheme_admin_headers, seed_scheme, make_payload):
    body = make_payload(scheme_id=seed_scheme.id + 100).model_dump(mode="json")
    resp = await client.post("/api/v1/claims", json=body, headers=scheme_admin_headers)
    assert resp.status_code == 404


async def test_create_claim_endpoint_requires_auth(client, make_payload):
    resp = await client.post("/api/v1/claims", json=make_payload().model_dump(mode="json"))
    assert resp.status_code == 401
