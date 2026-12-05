from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Account
from app.security import require_worker_auth

router = APIRouter(
    prefix="/api/accounts",
    tags=["accounts"],
    dependencies=[Depends(require_worker_auth)],
)


def _mask_key(key: str) -> str:
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}...{key[-4:]}"


class AccountCreateRequest(BaseModel):
    funpay_golden_key: str


class AccountItem(BaseModel):
    id: int
    golden_key_masked: str
    status: str


@router.get("", response_model=list[AccountItem])
async def list_accounts(db: AsyncSession = Depends(get_db)) -> list[AccountItem]:
    result = await db.execute(select(Account))
    return [
        AccountItem(
            id=acc.id,
            golden_key_masked=_mask_key(acc.funpay_golden_key),
            status=acc.status,
        )
        for acc in result.scalars().all()
    ]


@router.post("", response_model=AccountItem, status_code=status.HTTP_201_CREATED)
async def add_account(
    body: AccountCreateRequest,
    db: AsyncSession = Depends(get_db),
) -> AccountItem:
    key = body.funpay_golden_key.strip()
    if len(key) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Некорректный golden_key",
        )

    account = Account(funpay_golden_key=key, status="active")
    db.add(account)
    await db.commit()
    await db.refresh(account)
    return AccountItem(
        id=account.id,
        golden_key_masked=_mask_key(account.funpay_golden_key),
        status=account.status,
    )


@router.delete("/{account_id}")
async def delete_account(
    account_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    account = await db.get(Account, account_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Аккаунт не найден",
        )
    await db.delete(account)
    await db.commit()
    return {"status": "deleted"}
