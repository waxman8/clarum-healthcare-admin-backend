import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from app.constants import AuditAction, BenefitBucket, ClaimStatus, ExGratiaCap, ExGratiaStatus, Role
from app.models.auth import AuditLog, User
from app.models.billing import BenefitBalance
from app.models.claims import Claim, ClaimLine, ExGratiaOverride
from app.repositories.claim import ClaimRepository
from app.repositories.ex_gratia import ExGratiaRepository
from app.schemas.ex_gratia import ClaimExGratiaRead, ExGratiaPropose, ExGratiaRead, ExGratiaReport, ExGratiaReportCase
from app.services.claim_hold_service import ClaimHoldService

ELIGIBLE = [ClaimStatus.REJECTED, ClaimStatus.PARTIAL, ClaimStatus.HOLD]


class ExGratiaService:
    def __init__(self, repo: ExGratiaRepository, claim_repo: ClaimRepository, hold_service: ClaimHoldService):
        self.repo = repo
        self.claim_repo = claim_repo
        self.hold_service = hold_service

    async def _claim(self, claim_id: int, scheme_id: Optional[int]) -> Claim:
        claim = await self.claim_repo.get_by_id(claim_id, scheme_id=scheme_id)
        if not claim:
            raise HTTPException(status_code=404, detail="Claim not found")
        return claim

    async def _cap(self, scheme_id: int) -> int:
        cap = await self.repo.get_cap(scheme_id)
        return ExGratiaCap.DEFAULT_CENTS if cap is None else cap

    async def _pending(self, override_id: int, scheme_id: Optional[int]) -> ExGratiaOverride:
        override = await self.repo.get(override_id, scheme_id)
        if not override:
            raise HTTPException(status_code=404, detail="Ex-gratia proposal not found")
        if override.status != ExGratiaStatus.PROPOSED:
            raise HTTPException(status_code=400, detail="Ex-gratia proposal has already been decided")
        return override

    async def for_claim(self, claim_id: int, scheme_id: Optional[int]) -> ClaimExGratiaRead:
        claim = await self._claim(claim_id, scheme_id)
        items = await self.repo.list_for_claim(claim.id, claim.scheme_id)
        return ClaimExGratiaRead(
            cap_cents=await self._cap(claim.scheme_id),
            approved_cents=sum(i.amount_cents for i in items if i.status in ExGratiaStatus.GRANTED),
            items=[ExGratiaRead.model_validate(i) for i in items],
        )

    async def propose(self, claim_id: int, payload: ExGratiaPropose, actor: User, scheme_id: Optional[int]) -> ExGratiaOverride:
        claim = await self._claim(claim_id, scheme_id)
        if claim.status not in ELIGIBLE:
            raise HTTPException(status_code=400, detail="Ex-gratia can only be proposed on rejected, partial or held claims")
        reason = payload.reason.strip()
        if not reason:
            raise HTTPException(status_code=400, detail="A reason is required")
        existing = await self.repo.list_for_claim(claim.id, claim.scheme_id)
        if any(i.status == ExGratiaStatus.PROPOSED for i in existing):
            raise HTTPException(status_code=400, detail="This claim already has an open ex-gratia proposal")

        now = datetime.now(timezone.utc)
        override = ExGratiaOverride(
            scheme_id=claim.scheme_id, claim_id=claim.id, proposed_by_user_id=actor.id, proposed_at=now,
            reason=reason, amount_cents=payload.amount_cents, status=ExGratiaStatus.PROPOSED,
            status_changed_at=now, status_changed_by=actor.id, status_reason=reason,
            created_by=actor.id, updated_by=actor.id,
        )
        await self.repo.add(override)
        await self._audit(override, actor, AuditAction.EX_GRATIA_PROPOSE, None, reason)
        return override

    async def approve(self, override_id: int, actor: User, scheme_id: Optional[int]) -> ExGratiaOverride:
        override = await self._pending(override_id, scheme_id)
        if override.proposed_by_user_id == actor.id:
            raise HTTPException(status_code=400, detail="You cannot approve your own ex-gratia proposal")
        claim = await self._claim(override.claim_id, override.scheme_id)
        if claim.status not in ELIGIBLE:
            raise HTTPException(status_code=400, detail="Claim is no longer eligible for ex-gratia")

        items = await self.repo.list_for_claim(claim.id, claim.scheme_id)
        granted = sum(i.amount_cents for i in items if i.status in ExGratiaStatus.GRANTED)
        cap = await self._cap(claim.scheme_id)
        if granted + override.amount_cents > cap and actor.role != Role.SUPER_ADMIN:
            raise HTTPException(status_code=403, detail="Amount exceeds the scheme's ex-gratia cap and needs super admin approval")

        now = datetime.now(timezone.utc)
        amount = override.amount_cents
        if claim.status == ClaimStatus.HOLD:
            await self.hold_service.close_for_ex_gratia(claim, actor, override.reason)

        claim.lines.append(ClaimLine(
            tariff_code=ExGratiaCap.TARIFF_CODE,
            description=f"Ex-gratia payment: {override.reason}"[:500],
            quantity=1,
            billed_amount=0,
            approved_amount=amount,
            member_liability=0,
            benefit_bucket=BenefitBucket.EX_GRATIA_POOL,
        ))
        claim.total_approved = (claim.total_approved or 0) + amount
        claim.total_scheme_liability = (claim.total_scheme_liability or 0) + amount
        claim.updated_at = now

        year = claim.date_of_service_from.year
        balance = await self.repo.get_balance(claim.member_id, claim.scheme_id, BenefitBucket.EX_GRATIA_POOL, year)
        if balance is None:
            balance = BenefitBalance(
                member_id=claim.member_id, scheme_id=claim.scheme_id, benefit_category=BenefitBucket.EX_GRATIA_POOL,
                benefit_year=year, opening_balance_cents=0, used_cents=0, reserved_cents=0, visits_used=0,
            )
            await self.repo.add(balance)
        balance.used_cents = (balance.used_cents or 0) + amount
        balance.last_updated = now

        override.approved_by_user_id = actor.id
        override.approved_at = now
        self._transition(override, ExGratiaStatus.APPROVED, actor, override.reason, now)
        await self.repo.flush()
        await self._audit(override, actor, AuditAction.EX_GRATIA_APPROVE, ExGratiaStatus.PROPOSED, override.reason,
                          {"cap_cents": cap, "above_cap": granted + amount > cap, "claim_status": claim.status})
        return override

    async def reject(self, override_id: int, reason: str, actor: User, scheme_id: Optional[int]) -> ExGratiaOverride:
        override = await self._pending(override_id, scheme_id)
        reason = (reason or "").strip()
        if not reason:
            raise HTTPException(status_code=400, detail="A reason is required to reject an ex-gratia proposal")
        self._transition(override, ExGratiaStatus.REJECTED, actor, reason, datetime.now(timezone.utc))
        await self.repo.flush()
        await self._audit(override, actor, AuditAction.EX_GRATIA_REJECT, ExGratiaStatus.PROPOSED, reason)
        return override

    async def report(self, year: int, scheme_id: Optional[int]) -> ExGratiaReport:
        rows = await self.repo.list_for_year(year, scheme_id)
        totals = {s: 0 for s in ExGratiaStatus.ALL}
        cases = []
        for override, number in rows:
            totals[override.status] = totals.get(override.status, 0) + override.amount_cents
            cases.append(ExGratiaReportCase(**ExGratiaRead.model_validate(override).model_dump(), claim_number=number))
        return ExGratiaReport(
            year=year, total_cases=len(cases),
            approved_cents=sum(totals[s] for s in ExGratiaStatus.GRANTED),
            totals_by_status=totals, cases=cases,
        )

    def _transition(self, override: ExGratiaOverride, status: str, actor: User, reason: str, now: datetime) -> None:
        override.status = status
        override.status_changed_at = now
        override.status_changed_by = actor.id
        override.status_reason = reason
        override.updated_by = actor.id

    async def _audit(self, override: ExGratiaOverride, actor: User, action: str, old_status: Optional[str],
                     reason: str, extra: Optional[dict] = None) -> None:
        await self.repo.add(AuditLog(
            user_id=actor.id, user_role=actor.role, scheme_id=override.scheme_id,
            entity_type="claim", entity_id=override.claim_id, action=action,
            old_value=json.dumps({"status": old_status}) if old_status else None,
            new_value=json.dumps({
                "ex_gratia_id": override.id, "status": override.status, "amount_cents": override.amount_cents,
                "reason": reason, "proposed_by_user_id": override.proposed_by_user_id, **(extra or {}),
            }),
            reason=reason[:500],
        ))
