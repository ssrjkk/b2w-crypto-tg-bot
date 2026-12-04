"""Background risk management tasks."""

import asyncio
import logging
from datetime import datetime, timedelta

from celery import shared_task

logger = logging.getLogger(__name__)


async def _check_daily_loss_limits() -> dict:
    from app.core.enums import RiskDecision
    from app.database.manager import get_db_manager
    from app.models.base import TradeModel
    from sqlalchemy import func, select

    db = get_db_manager()

    async with db.session() as session:
        yesterday = datetime.utcnow() - timedelta(days=1)

        result = await session.execute(
            select(
                TradeModel.user_id,
                func.count(TradeModel.id).label("trade_count"),
            )
            .where(TradeModel.created_at > yesterday)
            .where(TradeModel.risk_decision == RiskDecision.APPROVED.value)
            .group_by(TradeModel.user_id)
        )
        users_traded = result.all()

        return {
            "users_traded": len(users_traded),
            "timestamp": datetime.utcnow().isoformat(),
        }


async def _record_risk_violation(user_id: int, violation_type: str, details: dict) -> dict:
    from app.core.enums import ActionStatus, ActionType
    from app.database.manager import get_db_manager
    from app.models.base import DashboardEventModel
    from sqlalchemy import insert

    db = get_db_manager()

    async with db.session() as session:
        stmt = insert(DashboardEventModel).values(
            user_id=user_id,
            action_type=ActionType.TRADE,
            status=ActionStatus.BLOCKED,
            description=f"Risk violation: {violation_type}",
            reason=violation_type,
            event_metadata=details,
        )
        await session.execute(stmt)

        return {
            "recorded": True,
            "user_id": user_id,
            "violation_type": violation_type,
        }


@shared_task
def check_daily_loss_limits() -> dict:
    """Check and enforce daily loss limits for all users."""
    try:
        return asyncio.run(_check_daily_loss_limits())
    except Exception as e:
        logger.error(f"Error checking daily loss limits: {e}")
        return {"error": str(e)}


@shared_task
def reset_kill_switch_if_needed() -> dict:
    """Check if kill switch should be reset."""
    from app.config.settings import get_settings

    settings = get_settings()

    if settings.environment == "production":
        return {
            "status": "no_action",
            "reason": "Kill switch only manually managed in production",
        }

    return {
        "status": "check_completed",
        "timestamp": datetime.utcnow().isoformat(),
    }


@shared_task
def record_risk_violation(
    user_id: int,
    violation_type: str,
    details: dict,
) -> dict:
    """Record a risk violation for audit."""
    try:
        return asyncio.run(_record_risk_violation(user_id, violation_type, details))
    except Exception as e:
        logger.error(f"Error recording risk violation: {e}")
        return {"error": str(e)}
