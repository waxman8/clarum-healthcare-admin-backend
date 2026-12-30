"""Single entry point for creating claims.

Every ingest path (manual capture today; batch and member submission later)
should go through ClaimIngestService.ingest so that pre-ingest checks live in
one place.
"""
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.dependencies import _effective_scheme_id
from app.constants import ClaimHoldReason, ClaimSource, ClaimStatus, DuplicateStatus
from app.models.auth import User
from app.models.claims import Claim, ClaimLine
from app.models.members import Dependant, Member
from app.models.reference import ICD10Code, TariffCode
from app.repositories.claim import ClaimRepository
from app.repositories.claim_hold import ClaimHoldRepository
from app.schemas.claims import ClaimCreate
from app.services.claim_hold_service import ClaimHoldService
from app.services.duplicate_detector import DuplicateDetector


def generate_claim_number(sequence: int) -> str:
    now = datetime.now()
    return f"CLM-{now.strftime('%Y%m')}-{sequence:06d}"


class ClaimIngestService:
    """Creates a Claim and its ClaimLines from a ClaimCreate payload."""

    async def ingest(
        self,
        payload: ClaimCreate,
        current_user: User,
        source: str,
        db: AsyncSession,
    ) -> Claim:
        """Validate and persist a new claim, returning it with relations loaded.

        Flushes but does not commit; the caller's session lifecycle commits.
        """
        if source not in ClaimSource.ALL:
            raise HTTPException(status_code=400, detail="Invalid claim source")

        scheme_id = _effective_scheme_id(current_user)
        if scheme_id is not None and scheme_id != payload.scheme_id:
            raise HTTPException(status_code=404, detail="Scheme not found")

        member_result = await db.execute(
            select(Member.id).where(Member.id == payload.member_id, Member.scheme_id == payload.scheme_id)
        )
        if member_result.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Member not found")

        if payload.dependant_id is not None:
            dependant_result = await db.execute(
                select(Dependant.id).where(
                    Dependant.id == payload.dependant_id, Dependant.member_id == payload.member_id
                )
            )
            if dependant_result.scalar_one_or_none() is None:
                raise HTTPException(status_code=404, detail="Dependant not found")

        # Claim numbers are globally unique, so the sequence spans all schemes.
        count_result = await db.execute(select(func.count(Claim.id)))
        count = count_result.scalar() + 1
        claim_number = generate_claim_number(count)

        total_billed = sum(line.billed_amount for line in payload.lines)

        # Check for PMB
        is_pmb = False
        for line in payload.lines:
            if line.icd10_code:
                icd_result = await db.execute(
                    select(ICD10Code).where(ICD10Code.code == line.icd10_code, ICD10Code.is_pmb == True)
                )
                if icd_result.scalar_one_or_none():
                    is_pmb = True
                    break

        claim = Claim(
            claim_number=claim_number,
            scheme_id=payload.scheme_id,
            member_id=payload.member_id,
            dependant_id=payload.dependant_id,
            provider_id=payload.provider_id,
            auth_number=payload.auth_number,
            date_of_service_from=payload.date_of_service_from,
            date_of_service_to=payload.date_of_service_to,
            date_received=date.today(),
            claim_type=payload.claim_type,
            status=ClaimStatus.RECEIVED,
            source=source,
            total_billed=total_billed,
            is_pmb=is_pmb,
        )
        db.add(claim)
        await db.flush()

        for line_data in payload.lines:
            # Get NHRPL rate
            nhrpl_rate = None
            tariff_result = await db.execute(
                select(TariffCode).where(TariffCode.code == line_data.tariff_code)
            )
            tariff = tariff_result.scalar_one_or_none()
            if tariff:
                nhrpl_rate = tariff.nhrpl_rate

            # Check if PMB line
            is_pmb_line = False
            if line_data.icd10_code:
                icd_result = await db.execute(
                    select(ICD10Code).where(ICD10Code.code == line_data.icd10_code, ICD10Code.is_pmb == True)
                )
                is_pmb_line = icd_result.scalar_one_or_none() is not None

            line = ClaimLine(
                claim_id=claim.id,
                tariff_code=line_data.tariff_code,
                description=line_data.description,
                icd10_code=line_data.icd10_code,
                quantity=line_data.quantity,
                billed_amount=line_data.billed_amount,
                nhrpl_rate=nhrpl_rate,
                is_pmb_line=is_pmb_line,
            )
            db.add(line)

        await db.flush()

        result = await db.execute(
            select(Claim)
            .options(
                selectinload(Claim.member),
                selectinload(Claim.provider),
                selectinload(Claim.lines),
                selectinload(Claim.dependant),
            )
            .where(Claim.id == claim.id, Claim.scheme_id == payload.scheme_id)
            .execution_options(populate_existing=True)
        )
        claim = result.scalar_one()

        duplicate = await DuplicateDetector(db).check(claim)
        if duplicate.status == DuplicateStatus.DUPLICATE:
            hold_service = ClaimHoldService(ClaimHoldRepository(db), ClaimRepository(db))
            await hold_service.hold(
                claim,
                ClaimHoldReason.DUPLICATE_SUSPECTED,
                f"Possible duplicate of {', '.join(duplicate.match_numbers)}",
                None,
            )
        return claim
