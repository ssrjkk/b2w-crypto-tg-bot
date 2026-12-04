"""Background dashboard tasks."""

import asyncio
import logging
from datetime import datetime, timedelta

from celery import shared_task

logger = logging.getLogger(__name__)


async def _cleanup_old_events(days_to_keep: int) -> dict:
    from app.database.manager import get_db_manager
    from app.models.base import DashboardEventModel
    from sqlalchemy import delete

    db = get_db_manager()
    cutoff = datetime.utcnow() - timedelta(days=days_to_keep)

    async with db.session() as session:
        stmt = delete(DashboardEventModel).where(DashboardEventModel.created_at < cutoff)
        result = await session.execute(stmt)

        return {
            "deleted": result.rowcount,
            "cutoff_date": cutoff.isoformat(),
            "timestamp": datetime.utcnow().isoformat(),
        }


async def _generate_daily_report() -> dict:
    from app.database.manager import get_db_manager
    from app.models.base import DashboardEventModel, TradeModel
    from sqlalchemy import func, select

    db = get_db_manager()
    yesterday = datetime.utcnow() - timedelta(days=1)

    async with db.session() as session:
        events_result = await session.execute(
            select(func.count(DashboardEventModel.id)).where(
                DashboardEventModel.created_at > yesterday
            )
        )
        total_events = events_result.scalar()

        trades_result = await session.execute(
            select(func.count(TradeModel.id)).where(TradeModel.created_at > yesterday)
        )
        total_trades = trades_result.scalar()

        return {
            "date": yesterday.date().isoformat(),
            "total_events": total_events,
            "total_trades": total_trades,
            "timestamp": datetime.utcnow().isoformat(),
        }


@shared_task
def cleanup_old_events(days_to_keep: int = 90) -> dict:
    """Clean up old dashboard events."""
    try:
        return asyncio.run(_cleanup_old_events(days_to_keep))
    except Exception as e:
        logger.error(f"Error cleaning up events: {e}")
        return {"error": str(e)}


@shared_task
def generate_daily_report() -> dict:
    """Generate daily activity report."""
    try:
        return asyncio.run(_generate_daily_report())
    except Exception as e:
        logger.error(f"Error generating daily report: {e}")
        return {"error": str(e)}
