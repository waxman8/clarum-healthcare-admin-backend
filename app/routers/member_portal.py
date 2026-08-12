from typing import List, Optional
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.dependencies import get_current_portal_member
from app.database import get_db
from app.models.auth import Scheme, SchemeTheme
from app.models.claims import Claim
from app.models.members import BenefitLimit, Member
from app.schemas.member_portal import (
    PortalAuthResponse,
    PortalBenefitLimitResponse,
    PortalClaimLineResponse,
    PortalClaimResponse,
    PortalMagicLinkRequest,
    PortalMemberProfileResponse,
    PortalThemeResponse,
    PortalVerifyRequest,
)
from app.services.member_portal_service import MemberPortalService

router = APIRouter(prefix="/api/v1/portal", tags=["Member Portal"])


@router.post("/auth/login", summary="Request magic link login email")
async def request_magic_link(
    payload: PortalMagicLinkRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    ip_address = request.client.host if request.client else None
    return await MemberPortalService.request_magic_link(db, payload.email, ip_address)


@router.post("/auth/verify", response_model=PortalAuthResponse, summary="Verify magic link token")
async def verify_magic_link(
    payload: PortalVerifyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    ip_address = request.client.host if request.client else None
    return await MemberPortalService.verify_magic_link(db, payload.token, ip_address)


@router.get("/me", response_model=PortalMemberProfileResponse, summary="Get logged-in member profile")
async def get_portal_profile(
    current_member: Member = Depends(get_current_portal_member),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Member)
        .options(selectinload(Member.plan_option), selectinload(Member.scheme))
        .where(Member.id == current_member.id)
    )
    result = await db.execute(stmt)
    member = result.scalar_one()

    # Mask ID number
    raw_id = member.id_number or ""
    if len(raw_id) == 13:
        masked_id = raw_id[:6] + "*****" + raw_id[11:]
    elif len(raw_id) > 4:
        masked_id = raw_id[:2] + "*" * (len(raw_id) - 4) + raw_id[-2:]
    else:
        masked_id = "****"

    plan_name = member.plan_option.name if member.plan_option else "Standard Plan"
    scheme_name = member.scheme.name if member.scheme else "Clarum Health"

    return PortalMemberProfileResponse(
        id=member.id,
        membership_number=member.membership_number,
        first_name=member.first_name,
        surname=member.surname,
        masked_id_number=masked_id,
        email=member.email,
        cell_number=member.cell_number,
        plan_option_name=plan_name,
        scheme_name=scheme_name,
        status=member.status,
        join_date=member.join_date,
    )


@router.get("/benefits", response_model=List[PortalBenefitLimitResponse], summary="Get member benefit limits")
async def get_portal_benefits(
    current_member: Member = Depends(get_current_portal_member),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(BenefitLimit).where(BenefitLimit.plan_option_id == current_member.plan_option_id)
    result = await db.execute(stmt)
    limits = result.scalars().all()

    response = []
    for lim in limits:
        rem = max(0, lim.limit_value - lim.applied_value)
        response.append(
            PortalBenefitLimitResponse(
                id=lim.id,
                category=lim.benefit_category,
                limit_type=lim.limit_type,
                limit_value=lim.limit_value,
                applied_value=lim.applied_value,
                remaining_value=rem,
                benefit_year=lim.benefit_year,
            )
        )
    return response


@router.get("/claims", response_model=List[PortalClaimResponse], summary="Get member claims history")
async def get_portal_claims(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_member: Member = Depends(get_current_portal_member),
    db: AsyncSession = Depends(get_db),
):
    offset = (page - 1) * page_size
    stmt = (
        select(Claim)
        .options(selectinload(Claim.lines), selectinload(Claim.provider))
        .where(Claim.member_id == current_member.id)
        .order_by(Claim.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )
    result = await db.execute(stmt)
    claims = result.scalars().all()

    response = []
    for c in claims:
        line_responses = [
            PortalClaimLineResponse(
                id=line.id,
                tariff_code=line.tariff_code,
                description=getattr(line, "description", None),
                amount_cents=line.billed_amount or 0,
                approved_cents=line.approved_amount or 0,
                status=c.status or "received",
            )
            for line in c.lines
        ]
        response.append(
            PortalClaimResponse(
                id=c.id,
                claim_number=c.claim_number,
                service_date=c.date_of_service_from,
                status=c.status,
                total_billed_cents=c.total_billed or 0,
                total_approved_cents=c.total_approved or 0,
                member_liability_cents=c.total_member_liability or 0,
                created_at=c.created_at,
                provider_name=(c.provider.trading_name if c.provider else None),
                lines=line_responses,
            )
        )
    return response


@router.get("/theme", response_model=PortalThemeResponse, summary="Get portal scheme branding theme")
async def get_portal_theme(
    current_member: Member = Depends(get_current_portal_member),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(SchemeTheme).where(SchemeTheme.scheme_id == current_member.scheme_id)
    result = await db.execute(stmt)
    theme = result.scalar_one_or_none()

    scheme_stmt = select(Scheme).where(Scheme.id == current_member.scheme_id)
    scheme_res = await db.execute(scheme_stmt)
    scheme = scheme_res.scalar_one()

    palette = theme.palette if theme else "sapphire"

    return PortalThemeResponse(
        scheme_id=scheme.id,
        scheme_name=scheme.name,
        palette=palette,
    )
