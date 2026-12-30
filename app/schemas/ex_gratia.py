from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from app.constants import ExGratiaCap


class ExGratiaPropose(BaseModel):
    amount_cents: int = Field(gt=0, le=ExGratiaCap.MAX_CENTS)
    reason: str = Field(min_length=1, max_length=500)


class ExGratiaReject(BaseModel):
    reason: str = Field(default="", max_length=500)


class ExGratiaRead(BaseModel):
    id: int
    scheme_id: int
    claim_id: int
    proposed_by_user_id: int
    proposed_at: datetime
    reason: str
    amount_cents: int
    approved_by_user_id: Optional[int] = None
    approved_at: Optional[datetime] = None
    status: str
    status_changed_at: Optional[datetime] = None
    status_changed_by: Optional[int] = None
    status_reason: Optional[str] = None

    model_config = {"from_attributes": True}


class ClaimExGratiaRead(BaseModel):
    cap_cents: int
    approved_cents: int
    items: List[ExGratiaRead]


class ExGratiaReportCase(ExGratiaRead):
    claim_number: Optional[str] = None


class ExGratiaReport(BaseModel):
    year: int
    total_cases: int
    approved_cents: int
    totals_by_status: Dict[str, int]
    cases: List[ExGratiaReportCase]
