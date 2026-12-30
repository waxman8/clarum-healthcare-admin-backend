from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class ClaimHoldCreate(BaseModel):
    reason: str
    notes: Optional[str] = Field(default=None, max_length=2000)


class ClaimReleaseRequest(BaseModel):
    action: str
    notes: Optional[str] = Field(default=None, max_length=2000)
    reason: Optional[str] = Field(default=None, max_length=500)


class ClaimHoldRead(BaseModel):
    id: int
    scheme_id: int
    claim_id: int
    reason: str
    notes: Optional[str] = None
    held_by_user_id: Optional[int] = None
    held_at: datetime
    released_by_user_id: Optional[int] = None
    released_at: Optional[datetime] = None
    resolution: Optional[str] = None
    release_reason: Optional[str] = None
    release_notes: Optional[str] = None

    model_config = {"from_attributes": True}
