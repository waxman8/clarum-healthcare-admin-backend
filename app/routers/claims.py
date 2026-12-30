from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, or_
from sqlalchemy.orm import selectinload
from typing import Optional
import math
import json
from datetime import datetime, timezone, date

from app.database import get_db
from app.models.claims import Claim
from app.models.billing import ClaimAdjudicationLog
from app.models.auth import User, AuditLog
from app.schemas.claims import (
    ClaimCreate, ClaimAdjudicate, ClaimOverride,
    ClaimResponse, PaginatedClaimsResponse, RulesEngineResult, AuditTrailEntry
)
from app.auth.dependencies import get_current_user, _effective_scheme_id
from app.services.claim_ingest_service import ClaimIngestService
from app.services.rules_engine import run_rules_engine, run_full_adjudication
from app.constants import Role, ClaimSource, ClaimStatus, AuditAction, ClaimHoldReason, ClaimHoldResolution
from app.schemas.claim_holds import ClaimHoldCreate, ClaimHoldRead, ClaimReleaseRequest
from app.repositories.claim_hold import ClaimHoldRepository, open_hold_claim_ids
from app.services.claim_hold_service import ClaimHoldService
from app.schemas.claim_trace import TraceStage
from app.services.claim_trace_service import ClaimTraceService
from app.repositories import ClaimRepository

import logging
logger = logging.getLogger("app.claims")

router = APIRouter(prefix="/api/v1/claims", tags=["claims"])


def load_claim_with_relations(db: AsyncSession):
    return select(Claim).options(
        selectinload(Claim.member),
        selectinload(Claim.provider),
        selectinload(Claim.lines),
        selectinload(Claim.dependant),
    )


@router.post("", response_model=ClaimResponse)
async def create_claim(
    claim_data: ClaimCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    claim = await ClaimIngestService().ingest(claim_data, current_user, ClaimSource.API_MANUAL, db)
    claim_id = claim.id
    user_id = current_user.id
    # Persist the captured claim (and any duplicate hold) before adjudicating.
    await db.commit()
    if claim.status == ClaimStatus.RECEIVED and current_user.role in Role.CAN_ADJUDICATE:
        await _run_adjudication(db, claim_id, user_id)
    result = await db.execute(
        load_claim_with_relations(db)
        .where(Claim.id == claim_id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


@router.get("", response_model=PaginatedClaimsResponse)
async def list_claims(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = None,
    hold_reason: Optional[str] = None,
    member_id: Optional[int] = None,
    dependant_id: Optional[int] = None,
    provider_id: Optional[int] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = load_claim_with_relations(db)

    _sid = _effective_scheme_id(current_user)
    logger.debug(f"list_claims: user={current_user.email}, effective_sid={_sid}, status={status}")
    
    if _sid is not None:
        query = query.where(Claim.scheme_id == _sid)
    if status:
        query = query.where(Claim.status == status)
    if hold_reason:
        if hold_reason not in ClaimHoldReason.ALL:
            raise HTTPException(status_code=400, detail="Invalid hold reason")
        query = query.where(Claim.id.in_(open_hold_claim_ids(hold_reason, _sid)))
    if member_id:
        query = query.where(Claim.member_id == member_id)
    if dependant_id:
        query = query.where(Claim.dependant_id == dependant_id)
    if provider_id:
        query = query.where(Claim.provider_id == provider_id)
    if date_from:
        query = query.where(Claim.date_of_service_from >= date_from)
    if date_to:
        query = query.where(Claim.date_of_service_to <= date_to)

    query = query.order_by(Claim.created_at.desc())

    base_count = select(Claim)
    if _sid is not None:
        base_count = base_count.where(Claim.scheme_id == _sid)
    if status:
        base_count = base_count.where(Claim.status == status)
    if hold_reason:
        base_count = base_count.where(Claim.id.in_(open_hold_claim_ids(hold_reason, _sid)))
    if member_id:
        base_count = base_count.where(Claim.member_id == member_id)
    if dependant_id:
        base_count = base_count.where(Claim.dependant_id == dependant_id)
    count_query = select(func.count()).select_from(base_count.subquery())
    total = (await db.execute(count_query)).scalar()

    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    claims = result.scalars().all()
    logger.debug(f"list_claims: found {len(claims)} claims for page {page}")

    return PaginatedClaimsResponse(
        items=claims,
        total=total,
        page=page,
        page_size=page_size,
        pages=math.ceil(total / page_size) if total > 0 else 1,
    )


@router.get("/{claim_id}", response_model=ClaimResponse)
async def get_claim(
    claim_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _sid = _effective_scheme_id(current_user)
    logger.debug(f"get_claim: id_or_num={claim_id}, effective_sid={_sid}")
    cid_str = claim_id.strip()
    if cid_str.isdigit():
        query = load_claim_with_relations(db).where(or_(Claim.id == int(cid_str), Claim.claim_number == cid_str))
    else:
        query = load_claim_with_relations(db).where(Claim.claim_number == cid_str)
    if _sid is not None:
        query = query.where(Claim.scheme_id == _sid)
    result = await db.execute(query)
    claim = result.scalar_one_or_none()
    if not claim:
        logger.warning(f"get_claim: claim not found or filtered out for id_or_num={claim_id}")
        raise HTTPException(status_code=404, detail="Claim not found")
    
    logger.debug(f"get_claim: found claim id={claim.id}, number={claim.claim_number}")
    return claim


async def _lock_claim(db: AsyncSession, claim_id: int) -> Optional[str]:
    """Lock the claim row until the current transaction ends (PostgreSQL)."""
    result = await db.execute(
        select(Claim.status).where(Claim.id == claim_id).with_for_update()
    )
    return result.scalar_one_or_none()


async def _run_adjudication(db: AsyncSession, claim_id: int, user_id: int) -> str:
    """
    Run the full 7-stage adjudication pipeline within the request.
    The claim must already be durably committed. On failure, roll back the
    adjudication changes and leave the claim in received so it can be retried.
    """
    try:
        status = await _lock_claim(db, claim_id)
        if status is None:
            raise HTTPException(status_code=404, detail="Claim not found")
        if status not in [ClaimStatus.RECEIVED, ClaimStatus.IN_ADJUDICATION]:
            return status

        async with db.begin_nested():
            result = await db.execute(
                load_claim_with_relations(db)
                .where(Claim.id == claim_id)
                .execution_options(populate_existing=True)
            )
            claim = result.scalar_one()
            claim.status = ClaimStatus.IN_ADJUDICATION
            claim.updated_at = datetime.now(timezone.utc)
            await db.flush()

            await run_full_adjudication(db=db, claim=claim, persist_logs=True)

            total_approved = sum(line.approved_amount or 0 for line in claim.lines)
            total_member_liability = sum(line.member_liability or 0 for line in claim.lines)
            any_rejected = any((line.approved_amount or 0) == 0 for line in claim.lines)
            all_approved = all((line.approved_amount or 0) > 0 for line in claim.lines)

            claim.total_approved = total_approved
            claim.total_member_liability = total_member_liability
            claim.total_scheme_liability = total_approved

            if all_approved:
                claim.status = ClaimStatus.APPROVED
            elif any_rejected and total_approved == 0:
                claim.status = ClaimStatus.REJECTED
            else:
                claim.status = ClaimStatus.PARTIAL

            now = datetime.now(timezone.utc)
            claim.adjudicated_by = user_id
            claim.adjudicated_at = now
            claim.updated_at = now
            final_status = claim.status

            db.add(AuditLog(
                user_id=user_id,
                scheme_id=claim.scheme_id,
                entity_type="claim",
                entity_id=claim_id,
                action=AuditAction.ADJUDICATE,
                new_value=json.dumps({"status": claim.status, "total_approved": total_approved}),
            ))
            await db.flush()
        await db.commit()
        return final_status
    except Exception:
        logger.exception("Adjudication failed for claim %s; rolling back adjudication changes", claim_id)
        await db.rollback()
        status = await _lock_claim(db, claim_id)
        if status == ClaimStatus.IN_ADJUDICATION:
            result = await db.execute(select(Claim).where(Claim.id == claim_id))
            claim = result.scalar_one()
            claim.status = ClaimStatus.RECEIVED
            claim.updated_at = datetime.now(timezone.utc)
        await db.commit()
        return ClaimStatus.RECEIVED if status == ClaimStatus.IN_ADJUDICATION or status is None else status


@router.post("/{claim_id}/adjudicate")
async def adjudicate_claim(
    claim_id: int,
    adjudicate_data: ClaimAdjudicate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Runs adjudication within the request, including retries of received claims
    and claims left in in_adjudication. GET /claims/{id} returns the same result.
    """
    if current_user.role not in Role.CAN_ADJUDICATE:
        raise HTTPException(status_code=403, detail="Not authorised to adjudicate claims")

    repo = ClaimRepository(db)
    claim = await repo.get_by_id(claim_id, scheme_id=_effective_scheme_id(current_user))
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")
    status = await _lock_claim(db, claim_id)
    if status not in [ClaimStatus.RECEIVED, ClaimStatus.IN_ADJUDICATION]:
        raise HTTPException(status_code=400, detail="Claim cannot be adjudicated in its current status")

    final_status = await _run_adjudication(db, claim_id, current_user.id)
    message = (
        "Adjudication failed; the claim can be retried"
        if final_status == ClaimStatus.RECEIVED
        else "Adjudication completed"
    )
    return {"claim_id": claim_id, "status": final_status, "message": message}


def get_hold_service(db: AsyncSession = Depends(get_db)) -> ClaimHoldService:
    return ClaimHoldService(ClaimHoldRepository(db), ClaimRepository(db))


def _require_hold_role(current_user: User) -> None:
    if current_user.role not in Role.CAN_HOLD_CLAIM:
        raise HTTPException(status_code=403, detail="Not authorised to hold or release claims")


@router.post("/{claim_id}/hold", response_model=ClaimHoldRead)
async def hold_claim(
    claim_id: int,
    payload: ClaimHoldCreate,
    db: AsyncSession = Depends(get_db),
    service: ClaimHoldService = Depends(get_hold_service),
    current_user: User = Depends(get_current_user),
):
    _require_hold_role(current_user)
    claim = await service.get_claim(claim_id, _effective_scheme_id(current_user))
    await _lock_and_refresh_status(db, claim)
    return await service.hold(claim, payload.reason, payload.notes, current_user)


async def _lock_and_refresh_status(db: AsyncSession, claim: Claim) -> None:
    await _lock_claim(db, claim.id)
    await db.refresh(claim, attribute_names=["status"])


@router.post("/{claim_id}/release", response_model=ClaimHoldRead)
async def release_claim(
    claim_id: int,
    payload: ClaimReleaseRequest,
    db: AsyncSession = Depends(get_db),
    service: ClaimHoldService = Depends(get_hold_service),
    current_user: User = Depends(get_current_user),
):
    _require_hold_role(current_user)
    claim = await service.get_claim(claim_id, _effective_scheme_id(current_user))
    if payload.action == ClaimHoldResolution.PROCEED:
        user_id = current_user.id
        await _lock_and_refresh_status(db, claim)
        hold = await service.release_and_proceed(claim, current_user, payload.notes, payload.reason)
        # Persist the release first. If the request is interrupted, the claim
        # remains received and can be adjudicated again.
        claim.status = ClaimStatus.RECEIVED
        await db.commit()
        hold_response = ClaimHoldRead.model_validate(hold)
        await _run_adjudication(db, claim_id, user_id)
        return hold_response
    if payload.action == ClaimHoldResolution.REJECT:
        await _lock_and_refresh_status(db, claim)
        return await service.release_and_reject(claim, current_user, payload.reason, payload.notes)
    raise HTTPException(status_code=400, detail="Invalid release action")


@router.get("/{claim_id}/holds", response_model=list[ClaimHoldRead])
async def list_claim_holds(
    claim_id: int,
    service: ClaimHoldService = Depends(get_hold_service),
    current_user: User = Depends(get_current_user),
):
    _require_hold_role(current_user)
    claim = await service.get_claim(claim_id, _effective_scheme_id(current_user))
    return await service.list_holds(claim)


@router.post("/{claim_id}/override", response_model=ClaimResponse)
async def override_claim(
    claim_id: int,
    override_data: ClaimOverride,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in Role.CAN_OVERRIDE_CLAIM:
        raise HTTPException(status_code=403, detail="Not authorised to override claims")

    claim = await ClaimRepository(db).get_by_id(claim_id, scheme_id=_effective_scheme_id(current_user))
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")

    if claim.status == ClaimStatus.HOLD:
        raise HTTPException(status_code=400, detail="Claim is on hold. Release it before overriding its status")
    if override_data.override_status == ClaimStatus.HOLD:
        raise HTTPException(status_code=400, detail="Use the hold endpoint to put a claim on hold")

    old_status = claim.status
    claim.status = override_data.override_status
    claim.updated_at = datetime.now(timezone.utc)

    audit = AuditLog(
        user_id=current_user.id,
        scheme_id=claim.scheme_id,
        entity_type="claim",
        entity_id=claim_id,
        action=AuditAction.OVERRIDE,
        old_value=json.dumps({"status": old_status}),
        new_value=json.dumps({"status": override_data.override_status, "reason": override_data.reason}),
    )
    db.add(audit)
    await db.commit()

    result = await db.execute(load_claim_with_relations(db).where(Claim.id == claim_id))
    return result.scalar_one()


@router.get("/{claim_id}/audit-trail")
async def get_claim_audit_trail(
    claim_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    claim = await ClaimRepository(db).get_by_id(claim_id, scheme_id=_effective_scheme_id(current_user))
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")

    result = await db.execute(
        select(AuditLog)
        .where(AuditLog.entity_type == "claim", AuditLog.entity_id == claim_id)
        .order_by(AuditLog.timestamp.desc())
    )
    return result.scalars().all()


@router.get("/{claim_id}/adjudication-log")
async def get_adjudication_log(
    claim_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Return the full 7-stage adjudication log for a claim, grouped by stage.
    Written by run_full_adjudication(); empty if adjudicate has not been run yet.
    """
    logger.debug(f"get_adjudication_log: claim_id={claim_id}")
    claim_result = await db.execute(
        select(Claim).where(Claim.id == claim_id)
    )
    claim = claim_result.scalar_one_or_none()
    if not claim:
        logger.warning(f"get_adjudication_log: claim ID {claim_id} not found in DB")
        raise HTTPException(status_code=404, detail="Claim not found")
    
    _sid = _effective_scheme_id(current_user)
    logger.debug(f"get_adjudication_log: found claim ID={claim.id}, claim_number={claim.claim_number}, scheme_id={claim.scheme_id}, user_sid={_sid}")
    
    if _sid is not None and claim.scheme_id != _sid:
        logger.warning(f"get_adjudication_log: scheme mismatch. claim.scheme_id={claim.scheme_id}, user_sid={_sid}")
        raise HTTPException(status_code=404, detail="Claim not found")

    result = await db.execute(
        select(ClaimAdjudicationLog)
        .where(ClaimAdjudicationLog.claim_id == claim_id)
        .order_by(ClaimAdjudicationLog.stage, ClaimAdjudicationLog.id)
    )
    logs = result.scalars().all()

    # Group by stage number
    import json as _json
    stages: dict = {}
    for log in logs:
        stage_key = log.stage
        if stage_key not in stages:
            stages[stage_key] = {
                "stage": log.stage,
                "stage_name": log.stage_name,
                "entries": [],
            }
        stages[stage_key]["entries"].append({
            "id": log.id,
            "claim_line_id": log.claim_line_id,
            "rule_code": log.rule_code,
            "result": log.result,
            "detail": _json.loads(log.detail) if log.detail else {},
            "created_at": log.created_at.isoformat() if log.created_at else None,
        })

    return {
        "claim_id": claim_id,
        "stages": list(stages.values()),
    }


@router.get("/{claim_id}/trace", response_model=list[TraceStage])
async def get_claim_trace(
    claim_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in Role.CAN_ADJUDICATE:
        raise HTTPException(status_code=403, detail="Not authorised to view the adjudication trace")
    service = ClaimTraceService(ClaimRepository(db))
    return await service.get_trace(claim_id, _effective_scheme_id(current_user))


@router.get("/{claim_id}/rules")
async def get_claim_rules_engine(
    claim_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    claim = await ClaimRepository(db).get_by_id(claim_id, scheme_id=_effective_scheme_id(current_user))
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")

    lines_data = [
        {
            "tariff_code": line.tariff_code,
            "billed_amount": line.billed_amount,
            "icd10_code": line.icd10_code,
        }
        for line in claim.lines
    ]

    rules = await run_rules_engine(
        db=db,
        member_id=claim.member_id,
        provider_id=claim.provider_id,
        date_of_service_from=claim.date_of_service_from,
        claim_lines=lines_data,
        claim_id=claim_id,
    )
    return rules
