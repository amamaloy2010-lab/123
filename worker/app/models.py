from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    funpay_golden_key: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="inactive", nullable=False)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(String(500), nullable=False)


class VpsNode(Base):
    __tablename__ = "vps_nodes"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ip: Mapped[str] = mapped_column(String(64), nullable=False)
    port: Mapped[int] = mapped_column(Integer, default=8000, nullable=False)
    worker_token: Mapped[str] = mapped_column(
        String(128), unique=True, index=True, nullable=False
    )
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    os_info: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="ready", nullable=False)


class License(Base):
    __tablename__ = "licenses"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    worker_key: Mapped[str] = mapped_column(
        String(128), unique=True, index=True, nullable=False
    )
    user_telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class FunPayAccount(Base):
    __tablename__ = "funpay_accounts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    worker_key: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    golden_key: Mapped[str] = mapped_column(String(255), nullable=False)
    user_agent: Mapped[str] = mapped_column(String(500), nullable=False)
    funpay_username: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    funpay_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    balance: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    active_lots_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_sync: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
