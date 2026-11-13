from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class CreditStatusResponse(BaseModel):
    plan_code: str
    plan_name: str
    credit_balance: int
    trial_ends_at: Optional[datetime] = None
    next_refill_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
