import json
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import HTTPException

from app.constants import AuditAction, ClaimHoldReason, ClaimHoldResolution, ClaimStatus
from app.models.auth import AuditLog, User
from app.models.claims import Claim, ClaimHold
from app.repositories.claim import ClaimRepository
from app.repositories.claim_hold import ClaimHoldRepository


class ClaimHoldService:
    """State machine for holding and releasing claims."""

    def __init__(self, repo: ClaimHoldRepository, claim_repo: ClaimRepository):
        self.repo = repo
        self.claim_repo = claim_repo

    async def get_claim(self, claim_id: int, scheme_id: Optional[int]) -> Claim:
        claim = await self.claim_repo.get_by_id(claim_id, scheme_id=scheme_id)
        if not claim:
            raise HTTPException(status_code=404, detail="Claim not found")
        return claim

    async def list_holds(self, claim: Claim) -> List[ClaimHold]:
        return await self.repo.list_for_claim(claim.id, claim.scheme_id)

    async def hold(self, claim: Claim, reason: str, notes: Optional[str], actor: Optional[User]) -> ClaimHold:
        """Put a received claim on hold. actor=None records a system hold."""
        if reason not in ClaimHoldReason.ALL:
            raise HTTPException(status_code=400, detail="Invalid hold reason")
        if claim.status != ClaimStatus.RECEIVED:
            raise HTTPException(status_code=400, detail="Only received claims can be put on hold")

        actor_id = actor.id if actor else None
        hold = ClaimHold(
            scheme_id=claim.scheme_id,
            claim_id=claim.id,
            reason=reason,
            notes=notes,
            held_by_user_id=actor_id,
            held_at=datetime.now(timezone.utc),
            created_by=actor_id,
            updated_by=actor_id,
        )
        claim.status = ClaimStatus.HOLD
        claim.updated_at = datetime.now(timezone.utc)
        await self.repo.add(hold)
        await self._audit(claim, actor, AuditAction.HOLD, ClaimStatus.RECEIVED, {
            "status": ClaimStatus.HOLD, "hold_id": hold.id, "reason": reason, "notes": notes,
            "system": actor is None,
        }, reason)
        return hold

    async def release_and_proceed(
        self, claim: Claim, actor: User, notes: Optional[str] = None, reason: Optional[str] = None
    ) -> ClaimHold:
        hold = await self._open_hold(claim)
        await self._close(claim, hold, actor, ClaimHoldResolution.PROCEED, ClaimStatus.IN_ADJUDICATION, notes, reason)
        return hold

    async def release_and_reject(
        self, claim: Claim, actor: User, reason: Optional[str], notes: Optional[str] = None
    ) -> ClaimHold:
        hold = await self._open_hold(claim)
        reason = (reason or "").strip()
        if not reason:
            raise HTTPException(status_code=400, detail="A reason is required to reject a held claim")
        for line in claim.lines:
            line.rejection_reason_code = ClaimHoldResolution.REJECTION_CODE
            line.rejection_reason_text = reason
        await self._close(claim, hold, actor, ClaimHoldResolution.REJECT, ClaimStatus.REJECTED, notes, reason)
        return hold

    async def close_for_ex_gratia(self, claim: Claim, actor: User, reason: str) -> ClaimHold:
        hold = await self._open_hold(claim)
        await self._close(claim, hold, actor, ClaimHoldResolution.EX_GRATIA, ClaimStatus.PARTIAL, None, reason)
        return hold

    async def _open_hold(self, claim: Claim) -> ClaimHold:
        if claim.status != ClaimStatus.HOLD:
            raise HTTPException(status_code=400, detail="Claim is not on hold")
        hold = await self.repo.get_open(claim.id, claim.scheme_id)
        if not hold:
            raise HTTPException(status_code=400, detail="Claim has no open hold")
        return hold

    async def _close(
        self, claim: Claim, hold: ClaimHold, actor: User, resolution: str, new_status: str,
        notes: Optional[str], reason: Optional[str],
    ) -> None:
        now = datetime.now(timezone.utc)
        hold.released_by_user_id = actor.id
        hold.released_at = now
        hold.resolution = resolution
        hold.release_reason = reason
        hold.release_notes = notes
        hold.updated_by = actor.id
        claim.status = new_status
        claim.updated_at = now
        await self.repo.flush()
        await self._audit(claim, actor, AuditAction.RELEASE, ClaimStatus.HOLD, {
            "status": new_status, "hold_id": hold.id, "resolution": resolution, "reason": reason, "notes": notes,
        }, reason or resolution)

    async def _audit(self, claim: Claim, actor: Optional[User], action: str, old_status: str, new_value: dict, reason: str) -> None:
        await self.repo.add(AuditLog(
            user_id=actor.id if actor else None,
            user_role=actor.role if actor else None,
            scheme_id=claim.scheme_id,
            entity_type="claim",
            entity_id=claim.id,
            action=action,
            old_value=json.dumps({"status": old_status}),
            new_value=json.dumps(new_value),
            reason=reason[:500],
        ))
