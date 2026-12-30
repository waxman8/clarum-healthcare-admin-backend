import json
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.constants import BenefitBucket, PipelineStatus, RulesEngineStage, TraceStatus
from app.models.billing import ClaimAdjudicationLog
from app.models.claims import Claim
from app.repositories.claim import ClaimRepository
from app.schemas.claim_trace import TraceAmounts, TraceRule, TraceStage

STATUS_MAP = {
    PipelineStatus.FAIL: TraceStatus.REJECT,
    PipelineStatus.FLAG: TraceStatus.PARTIAL,
    PipelineStatus.PASS: TraceStatus.PASS,
    PipelineStatus.INFO: TraceStatus.PASS,
    PipelineStatus.OVERRIDE: TraceStatus.PASS,
}


def trace_status(result: str) -> str:
    return STATUS_MAP.get(result, TraceStatus.PASS)


def _detail(log: ClaimAdjudicationLog) -> Dict[str, Any]:
    if not log.detail:
        return {}
    try:
        value = json.loads(log.detail)
    except ValueError:
        return {"message": log.detail}
    return value if isinstance(value, dict) else {"value": value}


class ClaimTraceService:
    def __init__(self, repo: ClaimRepository):
        self.repo = repo

    async def get_trace(self, claim_id: int, scheme_id: Optional[int]) -> List[TraceStage]:
        claim = await self.repo.get_by_id(claim_id, scheme_id=scheme_id)
        if not claim:
            raise HTTPException(status_code=404, detail="Claim not found")
        logs = await self.repo.list_adjudication_logs(claim.id, claim.scheme_id)
        return self.build(claim, logs)

    def build(self, claim: Claim, logs: List[ClaimAdjudicationLog]) -> List[TraceStage]:
        if not logs:
            return []

        lines = {line.id: line for line in claim.lines if line.benefit_bucket != BenefitBucket.EX_GRATIA_POOL}
        running = {line_id: line.billed_amount or 0 for line_id, line in lines.items()}
        buckets: Dict[int, str] = {}
        grouped: Dict[str, List[ClaimAdjudicationLog]] = {}
        for log in logs:
            grouped.setdefault(log.stage_name, []).append(log)

        stages: List[TraceStage] = []
        for number, name in enumerate(RulesEngineStage.ORDER, start=1):
            entries = grouped.get(name, [])
            before = sum(running.values())
            rules: List[TraceRule] = []
            notes: List[str] = []
            liability = copay = 0
            for log in entries:
                detail = _detail(log)
                line = lines.get(log.claim_line_id)
                rules.append(TraceRule(
                    rule_code=log.rule_code, result=log.result, status=trace_status(log.result),
                    claim_line_id=log.claim_line_id, tariff_code=line.tariff_code if line else None, detail=detail,
                ))
                note = detail.get("message") or detail.get("reason") or detail.get("note")
                if isinstance(note, str) and note != "Not applicable":
                    text = f"{log.rule_code}: {note}"
                    if text not in notes:
                        notes.append(text)

                if log.result == PipelineStatus.FAIL:
                    for line_id in ([line.id] if line else list(running)):
                        running[line_id] = 0
                elif line and log.result == PipelineStatus.OVERRIDE:
                    running[line.id] = line.billed_amount or 0
                    buckets[line.id] = BenefitBucket.PMB_RISK
                if line and isinstance(detail.get("bucket"), str):
                    buckets[line.id] = detail["bucket"]
                if line and "approved_before_copay" in detail:
                    running[line.id] = int(detail["approved_before_copay"] or 0)
                    liability += int(detail.get("member_liability") or 0)
                    copay += int(detail.get("copayment") or 0)

            if name == RulesEngineStage.RATE_CALC:
                # Lines the rate stage skipped without a log entry are not paid.
                rated = {log.claim_line_id for log in entries}
                for line_id in running:
                    if line_id not in rated:
                        running[line_id] = 0
                liability = sum(line.member_liability or 0 for line in lines.values())

            after = sum(running.values())
            bucket_totals: Dict[str, int] = {}
            if name in (RulesEngineStage.SCHEME, RulesEngineStage.PMB_OVERRIDE, RulesEngineStage.RATE_CALC) and entries:
                for line_id, bucket in buckets.items():
                    bucket_totals[bucket] = bucket_totals.get(bucket, 0) + running[line_id]

            statuses = {r.status for r in rules}
            if not rules:
                status = TraceStatus.SKIPPED
            elif TraceStatus.REJECT in statuses:
                status = TraceStatus.REJECT
            elif TraceStatus.PARTIAL in statuses:
                status = TraceStatus.PARTIAL
            else:
                status = TraceStatus.PASS

            stamps = [log.created_at for log in entries if log.created_at]
            stages.append(TraceStage(
                stage=number, stage_name=name, status=status, matched_rules=rules,
                amounts=TraceAmounts(before_cents=before, after_cents=after, delta_cents=after - before,
                                     member_liability_cents=liability, copayment_cents=copay, buckets=bucket_totals),
                notes=notes, timestamp=max(stamps) if stamps else None,
            ))

        decisive = next((s for s in stages if s.status == TraceStatus.REJECT), None)
        if decisive is None:
            decisive = next((s for s in reversed(stages) if s.status != TraceStatus.SKIPPED), None)
        if decisive is not None:
            decisive.is_decisive = True
        return stages
