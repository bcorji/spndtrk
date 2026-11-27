from decimal import Decimal
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Receipt, ReceiptStatus
from app.models import Transaction
from app.schemas.receipt import ReceiptConfirmRequest, ReceiptReviewResponse
# from app.services.receipt_storage import save_receipt
# from app.services.receipt_storage import save_receipt, STORAGE_DIR
from app.services.receipt_storage import (
    save_receipt,
    get_receipt_path,
)
from app.services.ocr_service import extract_receipt_text
from app.services.ai_extraction_service import mock_extract_receipt, extract_receipt_with_openai
from app.core.dependencies import get_current_user

# Adjust these imports to your project.
from app.models import User
from app.schemas import receipt

router = APIRouter(prefix="/receipts", tags=["Receipts"])


def get_owned_receipt(
    db: Session,
    receipt_id: UUID,
    user_id: UUID,
) -> Receipt:
    receipt = (
        db.query(Receipt)
        .filter(
            Receipt.id == receipt_id,
            Receipt.user_id == user_id,
        )
        .first()
    )

    if receipt is None:
        raise HTTPException(status_code=404, detail="Receipt not found.")

    return receipt


@router.post("/upload")
async def upload_receipt(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    saved = await save_receipt(file)

    receipt = Receipt(
        user_id=current_user.id,
        original_filename=saved["original_filename"],
        stored_filename=saved["stored_filename"],
        mime_type=saved["mime_type"],
        storage_key=saved["storage_key"],
        status=ReceiptStatus.UPLOADED,
    )

    try:
        db.add(receipt)
        db.commit()
        db.refresh(receipt)

    except Exception:
        db.rollback()

        Path(saved["file_path"]).unlink(missing_ok=True)
        raise

    return {
        "receipt_id": str(receipt.id),
        "status": receipt.status.value,
        "filename": receipt.original_filename,
    }


@router.post("/{receipt_id}/extract", response_model=ReceiptReviewResponse)
async def extract_receipt(
    receipt_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    receipt = get_owned_receipt(
        db,
        receipt_id,
        current_user.id,
    )

    try:
        receipt.status = ReceiptStatus.PROCESSING
        db.commit()

        # ocr_text = extract_receipt_text(
        #     receipt.storage_key,
        #     receipt.mime_type,
        # )
        receipt_path = get_receipt_path(receipt.storage_key)

        ocr_text = extract_receipt_text(
            str(receipt_path),
            receipt.mime_type,
        ) # Replaced the commented-out code above

        if not ocr_text.strip():
            raise ValueError("No readable text found in the receipt.")

        # extracted = mock_extract_receipt(ocr_text)
        extracted = await extract_receipt_with_openai(ocr_text)

        # Send extracted information for user review
        receipt.extracted_data = extracted.model_dump(mode="json")
        receipt.status = ReceiptStatus.REVIEW

        db.commit()

        return ReceiptReviewResponse(
            receipt_id=str(receipt.id),
            status=receipt.status.value,
            extracted=extracted,
            confidence=None,
            warnings=[
                "AI extraction is currently in mock mode.",
                "Review all fields before creating a transaction.",
            ],
        )

    except Exception as exc:
        db.rollback()

        receipt = get_owned_receipt(
            db,
            receipt_id,
            current_user.id,
        )
        receipt.status = ReceiptStatus.FAILED
        db.commit()

        raise HTTPException(
            status_code=422,
            detail=f"Receipt extraction failed: {str(exc)}",
        )


@router.post("/{receipt_id}/confirm")
def confirm_receipt(
    receipt_id: UUID,
    # Replace with a Pydantic request schema in your implementation.
    payload: ReceiptConfirmRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    receipt = get_owned_receipt(
        db,
        receipt_id,
        current_user.id,
    )

    if receipt.status != ReceiptStatus.REVIEW:
        raise HTTPException(
            status_code=409,
            detail="Receipt is not ready for confirmation.",
        )

    try:
        # amount = Decimal(str(payload["amount"]))
        amount = payload.amount

        if not amount.is_finite() or amount <= 0:
            raise ValueError("Amount must be positive and finite.")

        transaction = Transaction(
            user_id=current_user.id,
            # amount=payload.amount,
            amount=amount,
            type=payload.type,
            category_id=payload.category_id,
            description=payload.description,
            transaction_date=payload.transaction_date,
            currency=payload.currency,
            # Add category_id if your transaction model supports it.
        )

        db.add(transaction)
        db.flush()

        receipt.transaction_id = transaction.id
        receipt.status = ReceiptStatus.CONFIRMED

        db.commit()
        db.refresh(transaction)

        return {
            "message": "Receipt confirmed and transaction created.",
            "transaction_id": str(transaction.id),
        }

    except (KeyError, ValueError, TypeError) as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))