from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel


class TraceRule(BaseModel):
    rule_code: str
    result: str
    status: str
    claim_line_id: Optional[int] = None
    tariff_code: Optional[str] = None
    detail: Dict[str, Any] = {}


class TraceAmounts(BaseModel):
    before_cents: int
    after_cents: int
    delta_cents: int
    member_liability_cents: int = 0
    copayment_cents: int = 0
    buckets: Dict[str, int] = {}


class TraceStage(BaseModel):
    stage: int
    stage_name: str
    status: str
    matched_rules: List[TraceRule]
    amounts: TraceAmounts
    notes: List[str]
    timestamp: Optional[datetime] = None
    is_decisive: bool = False
