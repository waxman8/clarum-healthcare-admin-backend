import time
from datetime import date, timedelta

import pytest
from sqlalchemy import insert, select

from app.constants import ClaimHoldReason, ClaimSource, ClaimStatus, DuplicateStatus, PipelineStatus
from app.models.billing import ClaimAdjudicationLog
from app.models.claims import Claim, ClaimHold, ClaimLine
from app.models.providers import Provider
from app.repositories.claim import ClaimRepository
from app.schemas.claims import ClaimCreate
from app.services.claim_ingest_service import ClaimIngestService
from app.services.duplicate_detector import DuplicateDetector
from app.services.rules_engine import run_full_adjudication, run_rules_engine
from tests.claim_helpers import make_claim

D = date(2026, 3, 1)


@pytest.mark.parametrize("first,second,expected", [
    ({"tariffs": ("0190",)}, {"tariffs": ("0190",)}, DuplicateStatus.DUPLICATE),
    ({"tariffs": ("0190", "0191")}, {"tariffs": ("0191", "0190")}, DuplicateStatus.DUPLICATE),
    ({"tariffs": ("0190", "0191")}, {"tariffs": ("0190",)}, DuplicateStatus.SUSPECT),
    ({"tariffs": ("0190",)}, {"tariffs": ("0191",)}, DuplicateStatus.SUSPECT),
    ({"tariffs": ("0190",)}, {"tariffs": ("0190", "0190")}, DuplicateStatus.SUSPECT),
    ({"service_date": D}, {"service_date": D + timedelta(days=1)}, DuplicateStatus.OK),
    ({"status": ClaimStatus.REJECTED}, {}, DuplicateStatus.OK),
    ({"received": date.today() - timedelta(days=91)}, {}, DuplicateStatus.OK),
    ({"received": date.today() - timedelta(days=90), "status": ClaimStatus.PAID}, {}, DuplicateStatus.DUPLICATE),
])
async def test_duplicate_scenarios(db_session, seed_member, seed_provider, first, second, expected):
    original = await make_claim(db_session, seed_member, seed_provider, **first)
    claim = await make_claim(db_session, seed_member, seed_provider, **second)
    result = await DuplicateDetector(db_session).check(claim)
    assert result.status == expected
    assert result.matches == ([] if expected == DuplicateStatus.OK else [original.id])
    assert (await DuplicateDetector(db_session).check(original)).status == DuplicateStatus.OK


async def test_different_provider_and_member(db_session, seed_member, seed_other_member, seed_provider):
    other = Provider(practice_number="PR-2", discipline_code="GP", provider_type="gp", trading_name="Other", is_active=True)
    db_session.add(other)
    await db_session.commit()
    await make_claim(db_session, seed_member, seed_provider)
    c1 = await make_claim(db_session, seed_member, other)
    c2 = await make_claim(db_session, seed_other_member, seed_provider, scheme_id=seed_member.scheme_id)
    assert (await DuplicateDetector(db_session).check(c1)).status == DuplicateStatus.OK
    assert (await DuplicateDetector(db_session).check(c2)).status == DuplicateStatus.OK


async def test_hard_match_wins_over_soft(db_session, seed_member, seed_provider):
    await make_claim(db_session, seed_member, seed_provider, tariffs=("0191",))
    hard = await make_claim(db_session, seed_member, seed_provider)
    claim = await make_claim(db_session, seed_member, seed_provider)
    result = await DuplicateDetector(db_session).check(claim)
    assert result.status == DuplicateStatus.DUPLICATE and result.matches == [hard.id]


async def test_cross_scheme_not_flagged(db_session, seed_member, seed_other_scheme, seed_provider):
    await make_claim(db_session, seed_member, seed_provider, scheme_id=seed_other_scheme.id)
    claim = await make_claim(db_session, seed_member, seed_provider)
    assert (await DuplicateDetector(db_session).check(claim)).status == DuplicateStatus.OK


def _payload(member, provider, tariff="0190"):
    return ClaimCreate(scheme_id=member.scheme_id, member_id=member.id, provider_id=provider.id,
                       date_of_service_from=D, date_of_service_to=D, claim_type="medical",
                       lines=[{"tariff_code": tariff, "billed_amount": 1000}])


@pytest.mark.parametrize("source", [ClaimSource.API_MANUAL, ClaimSource.MEMBER_SUBMISSION, ClaimSource.SWITCH_BATCH])
async def test_ingest_holds_hard_duplicate(db_session, seed_scheme_admin_user, seed_member, seed_provider, source):
    service = ClaimIngestService()
    first = await service.ingest(_payload(seed_member, seed_provider), seed_scheme_admin_user, source, db_session)
    second = await service.ingest(_payload(seed_member, seed_provider), seed_scheme_admin_user, source, db_session)
    assert first.status == ClaimStatus.RECEIVED
    assert second.status == ClaimStatus.HOLD
    hold = (await db_session.execute(select(ClaimHold).where(ClaimHold.claim_id == second.id))).scalar_one()
    assert hold.reason == ClaimHoldReason.DUPLICATE_SUSPECTED
    assert hold.held_by_user_id is None
    assert first.claim_number in hold.notes


async def test_soft_duplicate_flagged_in_adjudication(db_session, seed_scheme_admin_user, seed_member, seed_provider):
    service = ClaimIngestService()
    await service.ingest(_payload(seed_member, seed_provider), seed_scheme_admin_user, ClaimSource.API_MANUAL, db_session)
    await service.ingest(_payload(seed_member, seed_provider, "0191"), seed_scheme_admin_user, ClaimSource.API_MANUAL, db_session)
    third = await service.ingest(_payload(seed_member, seed_provider, "0192"), seed_scheme_admin_user, ClaimSource.API_MANUAL, db_session)
    assert third.status == ClaimStatus.RECEIVED
    await run_full_adjudication(db_session, third)
    log = (await db_session.execute(select(ClaimAdjudicationLog).where(
        ClaimAdjudicationLog.claim_id == third.id, ClaimAdjudicationLog.rule_code == DuplicateStatus.RULE_CODE))).scalar_one()
    assert log.result == PipelineStatus.FLAG


async def test_adm004_handles_multiple_matches(db_session, seed_member, seed_provider):
    await make_claim(db_session, seed_member, seed_provider, service_date=D - timedelta(days=2))
    await make_claim(db_session, seed_member, seed_provider, service_date=D - timedelta(days=1))
    claim = await make_claim(db_session, seed_member, seed_provider)
    loaded = await ClaimRepository(db_session).get_by_id(claim.id)
    results = await run_full_adjudication(db_session, loaded)
    assert next(r for r in results if r.rule_code == "ADM004").result == PipelineStatus.FLAG
    preview = await run_rules_engine(db_session, seed_member.id, seed_provider.id, D, [{"tariff_code": "0190", "billed_amount": 1}], claim.id)
    assert next(r for r in preview if r.rule == "Duplicate Check").status == PipelineStatus.FLAG


async def test_adm004_scoped_by_scheme(db_session, seed_member, seed_other_scheme, seed_provider):
    await make_claim(db_session, seed_member, seed_provider, scheme_id=seed_other_scheme.id)
    claim = await make_claim(db_session, seed_member, seed_provider)
    loaded = await ClaimRepository(db_session).get_by_id(claim.id)
    results = await run_full_adjudication(db_session, loaded)
    assert next(r for r in results if r.rule_code == "ADM004").result == PipelineStatus.PASS


async def test_detector_performance_500_claims(db_session, seed_member, seed_provider):
    base = dict(scheme_id=seed_member.scheme_id, member_id=seed_member.id, provider_id=seed_provider.id,
                date_received=date.today(), claim_type="medical", status=ClaimStatus.APPROVED, total_billed=100)
    await db_session.execute(insert(Claim), [
        {**base, "claim_number": f"PERF-{i}", "date_of_service_from": D - timedelta(days=i % 100 + 1),
         "date_of_service_to": D - timedelta(days=i % 100 + 1)} for i in range(500)])
    ids = (await db_session.execute(select(Claim.id))).scalars().all()
    await db_session.execute(insert(ClaimLine), [{"claim_id": i, "tariff_code": "0190", "billed_amount": 100} for i in ids])
    await db_session.commit()
    await make_claim(db_session, seed_member, seed_provider)
    claim = await make_claim(db_session, seed_member, seed_provider)
    detector = DuplicateDetector(db_session)
    best = float("inf")
    for _ in range(5):
        start = time.perf_counter()
        result = await detector.check(claim)
        best = min(best, time.perf_counter() - start)
    assert result.status == DuplicateStatus.DUPLICATE
    assert best < 0.05
