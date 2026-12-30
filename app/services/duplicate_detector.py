"""Duplicate-claim detection within a scheme."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from typing import List

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import BenefitBucket, ClaimStatus, DuplicateStatus
from app.models.claims import Claim, ClaimLine


@dataclass
class DuplicateResult:
    status: str = DuplicateStatus.OK
    matches: List[int] = field(default_factory=list)
    match_numbers: List[str] = field(default_factory=list)


class DuplicateDetector:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def check(self, claim: Claim) -> DuplicateResult:
        """Compare a claim with earlier claims for the same member, provider and service date."""
        window_start = claim.date_received - timedelta(days=DuplicateStatus.LOOKBACK_DAYS)
        candidates = (await self.db.execute(
            select(Claim.id, Claim.claim_number)
            .where(
                Claim.scheme_id == claim.scheme_id,
                Claim.member_id == claim.member_id,
                Claim.provider_id == claim.provider_id,
                Claim.date_of_service_from == claim.date_of_service_from,
                Claim.date_received >= window_start,
                Claim.id < claim.id,
                Claim.status != ClaimStatus.REJECTED,
            )
            .order_by(Claim.id)
        )).all()
        if not candidates:
            return DuplicateResult()

        ids = [c.id for c in candidates]
        rows = (await self.db.execute(
            select(ClaimLine.claim_id, ClaimLine.tariff_code).where(
                ClaimLine.claim_id.in_(ids + [claim.id]),
                or_(ClaimLine.benefit_bucket.is_(None), ClaimLine.benefit_bucket != BenefitBucket.EX_GRATIA_POOL),
            )
        )).all()
        codes: dict[int, list[str]] = defaultdict(list)
        for claim_id, code in rows:
            codes[claim_id].append(code)

        own = sorted(codes[claim.id])
        hard = [c for c in candidates if sorted(codes[c.id]) == own]
        matched = hard or candidates
        return DuplicateResult(
            status=DuplicateStatus.DUPLICATE if hard else DuplicateStatus.SUSPECT,
            matches=[c.id for c in matched],
            match_numbers=[c.claim_number for c in matched],
        )
