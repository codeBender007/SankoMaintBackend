from datetime import datetime
import re
from typing import Optional

from sqlalchemy.orm import Session

from app.models.machine.spare_part import SparePartTransaction

_TXN_SEQ_RE = re.compile(r"(\d+)$")


def generate_next_transaction_code(db: Session, year: Optional[int] = None) -> str:
    """Generate the next sequential TXN-YYYY-NNNN code within the current DB session."""
    target_year = year or datetime.now().year
    prefix = f"TXN-{target_year}-"
    existing_codes = (
        db.query(SparePartTransaction.transaction_code)
        .filter(SparePartTransaction.transaction_code.like(f"{prefix}%"))
        .all()
    )
    max_seq = 0
    for (code,) in existing_codes:
        if not code:
            continue
        match = _TXN_SEQ_RE.search(code)
        if match:
            seq = int(match.group(1))
            if seq > max_seq:
                max_seq = seq
    return f"{prefix}{max_seq + 1:04d}"


def build_spare_part_transaction(
    db: Session,
    *,
    part_id: int,
    part_name: str,
    transaction_type: str,
    quantity: int,
    previous_stock: int,
    updated_stock: int,
    machine_id: Optional[int] = None,
    machine_name: Optional[str] = None,
    breakdown_id: Optional[int] = None,
    issued_to_reference: Optional[str] = None,
    purpose: Optional[str] = None,
    transaction_date: Optional[datetime] = None,
    updated_by_user_id: Optional[int] = None,
    updated_by_name: Optional[str] = None,
) -> SparePartTransaction:
    """Create and flush a SparePartTransaction inside the caller's active transaction."""
    txn_dt = (
        transaction_date.replace(tzinfo=None, microsecond=0)
        if transaction_date is not None
        else datetime.now().replace(microsecond=0)
    )
    txn_code = generate_next_transaction_code(db, txn_dt.year)
    txn = SparePartTransaction(
        transaction_code=txn_code,
        PartId=part_id,
        part_name=(part_name or "")[:250],
        transaction_type=transaction_type,
        quantity=quantity,
        previous_stock=previous_stock,
        updated_stock=updated_stock,
        machine_id=machine_id,
        machine_name=machine_name[:300] if machine_name else None,
        breakdown_id=breakdown_id,
        issued_to_reference=issued_to_reference[:200] if issued_to_reference else None,
        purpose=purpose,
        transaction_date=txn_dt,
        updated_by_user_id=updated_by_user_id,
        updated_by_name=updated_by_name[:150] if updated_by_name else None,
    )
    db.add(txn)
    db.flush()  # Ensure next transaction in same DB transaction sees this transaction_code
    return txn
