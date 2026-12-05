from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, Integer, String, Text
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


class ChatCache(Base):
    __tablename__ = "chat_cache"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    last_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    unread: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AutoReplyRule(Base):
    __tablename__ = "autoreply_rules"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    keyword: Mapped[str] = mapped_column(String(128), nullable=False)
    response_text: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class OrderRecord(Base):
    __tablename__ = "order_records"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    price: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    buyer: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    buyer_chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="paid", nullable=False)
    delivered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AutoDeliveryRule(Base):
    __tablename__ = "autodelivery_rules"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    lot_keyword: Mapped[str] = mapped_column(String(128), nullable=False)
    delivery_text: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
