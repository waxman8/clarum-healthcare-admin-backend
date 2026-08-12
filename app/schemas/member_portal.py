from datetime import date, datetime
from typing import List, Optional
from pydantic import BaseModel, EmailStr


class PortalMagicLinkRequest(BaseModel):
    email: EmailStr


class PortalVerifyRequest(BaseModel):
    token: str


class PortalAuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    member_id: int
    scheme_id: int


class PortalMemberProfileResponse(BaseModel):
    id: int
    membership_number: str
    first_name: str
    surname: str
    masked_id_number: str
    email: Optional[str] = None
    cell_number: Optional[str] = None
    plan_option_name: str
    scheme_name: str
    status: str
    join_date: date

    class Config:
        from_attributes = True


class PortalBenefitLimitResponse(BaseModel):
    id: int
    category: str
    limit_type: str
    limit_value: int
    applied_value: int
    remaining_value: int
    benefit_year: int

    class Config:
        from_attributes = True


class PortalClaimLineResponse(BaseModel):
    id: int
    tariff_code: str
    description: Optional[str] = None
    amount_cents: int
    approved_cents: int
    status: str


class PortalClaimResponse(BaseModel):
    id: int
    claim_number: str
    service_date: date
    status: str
    total_billed_cents: int
    total_approved_cents: int
    member_liability_cents: int
    created_at: datetime
    provider_name: Optional[str] = None
    lines: List[PortalClaimLineResponse] = []

    class Config:
        from_attributes = True


class PortalThemeResponse(BaseModel):
    scheme_id: int
    scheme_name: str
    palette: str

    class Config:
        from_attributes = True
