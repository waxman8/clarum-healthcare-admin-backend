from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import _effective_scheme_id, get_current_user
from app.constants import Role
from app.database import get_db
from app.models.auth import User
from app.repositories.claim import ClaimRepository
from app.repositories.claim_hold import ClaimHoldRepository
from app.repositories.ex_gratia import ExGratiaRepository
from app.schemas.ex_gratia import ClaimExGratiaRead, ExGratiaPropose, ExGratiaRead, ExGratiaReject, ExGratiaReport
from app.services.claim_hold_service import ClaimHoldService
from app.services.ex_gratia_service import ExGratiaService

router = APIRouter(prefix="/api/v1", tags=["ex-gratia"])


def get_ex_gratia_service(db: AsyncSession = Depends(get_db)) -> ExGratiaService:
    claim_repo = ClaimRepository(db)
    return ExGratiaService(ExGratiaRepository(db), claim_repo, ClaimHoldService(ClaimHoldRepository(db), claim_repo))


def require_role(user: User, roles: list[str]) -> None:
    if user.role not in roles:
        raise HTTPException(status_code=403, detail="Not authorised for this ex-gratia action")


@router.post("/claims/{claim_id}/ex-gratia/propose", response_model=ExGratiaRead)
async def propose_ex_gratia(
    claim_id: int,
    payload: ExGratiaPropose,
    service: ExGratiaService = Depends(get_ex_gratia_service),
    current_user: User = Depends(get_current_user),
):
    require_role(current_user, Role.CAN_PROPOSE_EX_GRATIA)
    return await service.propose(claim_id, payload, current_user, _effective_scheme_id(current_user))


@router.get("/claims/{claim_id}/ex-gratia", response_model=ClaimExGratiaRead)
async def list_claim_ex_gratia(
    claim_id: int,
    service: ExGratiaService = Depends(get_ex_gratia_service),
    current_user: User = Depends(get_current_user),
):
    require_role(current_user, Role.CAN_PROPOSE_EX_GRATIA + Role.CAN_APPROVE_EX_GRATIA)
    return await service.for_claim(claim_id, _effective_scheme_id(current_user))


@router.post("/ex-gratia/{override_id}/approve", response_model=ExGratiaRead)
async def approve_ex_gratia(
    override_id: int,
    service: ExGratiaService = Depends(get_ex_gratia_service),
    current_user: User = Depends(get_current_user),
):
    require_role(current_user, Role.CAN_APPROVE_EX_GRATIA)
    return await service.approve(override_id, current_user, _effective_scheme_id(current_user))


@router.post("/ex-gratia/{override_id}/reject", response_model=ExGratiaRead)
async def reject_ex_gratia(
    override_id: int,
    payload: ExGratiaReject,
    service: ExGratiaService = Depends(get_ex_gratia_service),
    current_user: User = Depends(get_current_user),
):
    require_role(current_user, Role.CAN_APPROVE_EX_GRATIA)
    return await service.reject(override_id, payload.reason, current_user, _effective_scheme_id(current_user))


@router.get("/reports/ex-gratia", response_model=ExGratiaReport)
async def ex_gratia_report(
    year: int = Query(..., ge=2000, le=2100),
    service: ExGratiaService = Depends(get_ex_gratia_service),
    current_user: User = Depends(get_current_user),
):
    require_role(current_user, Role.CAN_APPROVE_EX_GRATIA)
    return await service.report(year, _effective_scheme_id(current_user))
