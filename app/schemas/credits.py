from datetime import datetime

from pydantic import BaseModel, ConfigDict


class CreditStatusResponse(BaseModel):
    plan_code: str
    plan_name: str
    credit_balance: int
    trial_ends_at: datetime | None = None
    next_refill_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)
