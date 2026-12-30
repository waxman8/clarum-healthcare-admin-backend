from datetime import date

import pytest
from fastapi import HTTPException

from app.constants import ClaimSource
from app.models.members import Dependant
from app.schemas.claims import ClaimCreate
from app.services.claim_ingest_service import ClaimIngestService


def payload(scheme_id, member_id, provider_id, dependant_id=None):
    return ClaimCreate(
        scheme_id=scheme_id, member_id=member_id, dependant_id=dependant_id, provider_id=provider_id,
        date_of_service_from=date(2026, 3, 1), date_of_service_to=date(2026, 3, 1), claim_type="medical",
        lines=[{"tariff_code": "0190", "billed_amount": 1000}],
    )


async def make_dependant(db, member):
    dep = Dependant(member_id=member.id, dependant_relationship="child", first_name="Kid", surname="Doe",
                    date_of_birth=date(2015, 1, 1), gender="F", dependant_code="01")
    db.add(dep)
    await db.commit()
    return dep


async def ingest(db, user, data):
    return await ClaimIngestService().ingest(data, user, ClaimSource.API_MANUAL, db)


async def test_member_from_other_scheme_rejected(db_session, seed_scheme, seed_scheme_admin_user, seed_other_member, seed_provider):
    with pytest.raises(HTTPException) as exc:
        await ingest(db_session, seed_scheme_admin_user, payload(seed_scheme.id, seed_other_member.id, seed_provider.id))
    assert exc.value.status_code == 404


async def test_dependant_of_other_member_rejected(db_session, seed_scheme, seed_scheme_admin_user, seed_member, seed_other_member, seed_provider):
    dep = await make_dependant(db_session, seed_other_member)
    with pytest.raises(HTTPException) as exc:
        await ingest(db_session, seed_scheme_admin_user, payload(seed_scheme.id, seed_member.id, seed_provider.id, dep.id))
    assert exc.value.status_code == 404


async def test_own_dependant_accepted(db_session, seed_scheme, seed_scheme_admin_user, seed_member, seed_provider):
    dep = await make_dependant(db_session, seed_member)
    claim = await ingest(db_session, seed_scheme_admin_user, payload(seed_scheme.id, seed_member.id, seed_provider.id, dep.id))
    assert claim.dependant.id == dep.id
