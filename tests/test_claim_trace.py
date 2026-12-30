import json

import pytest

from app.constants import PipelineStatus, RulesEngineStage, TraceStatus
from app.models.billing import ClaimAdjudicationLog
from app.models.reference import TariffCode
from app.repositories.claim import ClaimRepository
from app.services.claim_trace_service import ClaimTraceService, trace_status
from app.services.rules_engine import run_full_adjudication
from tests.claim_helpers import make_claim, make_user_headers


async def adjudicated(db, member, provider, **kw):
    db.add(TariffCode(code="0190", description="GP", nhrpl_rate=40000))
    await db.commit()
    claim = await make_claim(db, member, provider, **kw)
    loaded = await ClaimRepository(db).get_by_id(claim.id)
    await run_full_adjudication(db, loaded)
    await db.commit()
    return loaded


async def test_trace_has_seven_stages(client, db_session, claims_processor_headers, seed_member, seed_provider):
    claim = await adjudicated(db_session, seed_member, seed_provider)
    r = await client.get(f"/api/v1/claims/{claim.id}/trace", headers=claims_processor_headers)
    assert r.status_code == 200, r.text
    stages = r.json()
    assert [s["stage_name"] for s in stages] == RulesEngineStage.ORDER
    assert [s["stage"] for s in stages] == list(range(1, 8))
    rate = stages[-1]
    assert rate["amounts"]["before_cents"] == 50000
    assert rate["amounts"]["after_cents"] == 40000
    assert rate["amounts"]["delta_cents"] == -10000
    assert rate["amounts"]["member_liability_cents"] == 10000
    assert rate["is_decisive"]
    assert stages[0]["timestamp"]


async def test_unknown_icd_is_industry_stage(client, db_session, scheme_admin_headers, seed_member, seed_provider):
    claim = await adjudicated(db_session, seed_member, seed_provider, icd10="ZZ99")
    stages = (await client.get(f"/api/v1/claims/{claim.id}/trace", headers=scheme_admin_headers)).json()
    assert len(stages) == 7
    industry = stages[1]
    assert industry["status"] == TraceStatus.REJECT and industry["is_decisive"]
    assert industry["amounts"]["after_cents"] == 0
    assert stages[2]["status"] == TraceStatus.SKIPPED
    logs = await ClaimRepository(db_session).list_adjudication_logs(claim.id, claim.scheme_id)
    assert next(l.stage for l in logs if l.rule_code == "IND001") == 2


@pytest.mark.parametrize("result,expected", [
    (PipelineStatus.FAIL, TraceStatus.REJECT), (PipelineStatus.FLAG, TraceStatus.PARTIAL),
    (PipelineStatus.PASS, TraceStatus.PASS), (PipelineStatus.INFO, TraceStatus.PASS),
    (PipelineStatus.OVERRIDE, TraceStatus.PASS),
])
def test_status_mapping(result, expected):
    assert trace_status(result) == expected


async def test_legacy_grouping_and_override(db_session, seed_member, seed_provider):
    claim = await make_claim(db_session, seed_member, seed_provider)
    repo = ClaimRepository(db_session)
    loaded = await repo.get_by_id(claim.id)
    line_id = loaded.lines[0].id
    logs = [
        ClaimAdjudicationLog(stage=1, stage_name="INDUSTRY", rule_code="IND001", result="FAIL", claim_line_id=line_id, detail="not json"),
        ClaimAdjudicationLog(stage=6, stage_name="PMB_OVERRIDE", rule_code="PMB-S29", result="OVERRIDE", claim_line_id=line_id, detail=json.dumps({"reason": "PMB"})),
        ClaimAdjudicationLog(stage=7, stage_name="RATE_CALC", rule_code="RATE001", result="PASS", claim_line_id=line_id, detail=json.dumps({"approved_before_copay": 30000})),
    ]
    stages = ClaimTraceService(repo).build(loaded, logs)
    assert stages[0].status == TraceStatus.SKIPPED
    assert stages[1].notes == ["IND001: not json"]
    assert stages[5].amounts.after_cents == 50000
    assert stages[6].amounts.buckets == {"PMB_RISK": 30000}


async def test_empty_trace(client, db_session, scheme_admin_headers, seed_member, seed_provider):
    claim = await make_claim(db_session, seed_member, seed_provider)
    r = await client.get(f"/api/v1/claims/{claim.id}/trace", headers=scheme_admin_headers)
    assert r.status_code == 200 and r.json() == []


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_trace_is_read_only(client, db_session, scheme_admin_headers, seed_member, seed_provider, method):
    claim = await make_claim(db_session, seed_member, seed_provider)
    r = await client.request(method, f"/api/v1/claims/{claim.id}/trace", headers=scheme_admin_headers)
    assert r.status_code == 405


async def test_trace_access(client, db_session, call_centre_headers, seed_other_scheme, seed_member, seed_provider):
    claim = await make_claim(db_session, seed_member, seed_provider)
    assert (await client.get(f"/api/v1/claims/{claim.id}/trace", headers=call_centre_headers)).status_code == 403
    other = await make_user_headers(db_session, seed_other_scheme.id)
    assert (await client.get(f"/api/v1/claims/{claim.id}/trace", headers=other)).status_code == 404
