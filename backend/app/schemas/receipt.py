from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, ConfigDict

from app.models import TransactionType, ReceiptStatus

class ExtractedReceiptItem(BaseModel):
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    total_price: Decimal | None = None


class ReceiptExtraction(BaseModel):
    merchant: str | None = None
    transaction_date: date | None = None
    total_amount: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    payment_method: str | None = None
    items: list[ExtractedReceiptItem] = Field(default_factory=list)
    notes: str | None = None


class ReceiptReviewResponse(BaseModel):
    receipt_id: str
    status: ReceiptStatus
    extracted: ReceiptExtraction | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    warnings: list[str] = Field(default_factory=list)


class ReceiptConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    description: str = Field(min_length=1, max_length=255)
    type: TransactionType
    transaction_date: date
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    category_id: UUID | None = None