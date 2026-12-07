"""Audit log routes (admin-only)."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.middleware.auth import require_admin
from api.app.models.audit_log import AuditLog
from api.app.utils.pagination import PaginatedList, PaginationParams, paginated_list
from api.database import get_db
from shared.config import get_settings

router = APIRouter(prefix="/audit-logs", tags=["Audit Logs"])


@router.get("", dependencies=[Depends(require_admin)])
async def list_audit_logs(
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
    pagination: PaginationParams = Depends(),
    action: str | None = None,
    user_id: int | None = None,
    entity_type: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> PaginatedList:
    """List audit logs with optional filtering.

    Admin only.
    """
    query = select(AuditLog).order_by(AuditLog.created_at.desc())

    if action:
        query = query.where(AuditLog.action == action)
    if user_id:
        query = query.where(AuditLog.user_id == user_id)
    if entity_type:
        query = query.where(AuditLog.entity_type == entity_type)
    tz = ZoneInfo(get_settings().app_timezone)
    if date_from:
        query = query.where(AuditLog.created_at >= datetime.combine(date_from, time.min, tzinfo=tz))
    if date_to:
        end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz)
        query = query.where(AuditLog.created_at < end)

    page = await paginated_list(db, query, skip=pagination.skip, limit=pagination.limit)
    # ORM rows are not JSON-serialisable; the list 500'd until the report used it.
    page.items = [
        {
            "id": log.id,
            "created_at": log.created_at,
            "user_id": log.user_id,
            "username": log.username,
            "action": log.action,
            "entity_type": log.entity_type,
            "entity_id": log.entity_id,
            "details": log.details,
            "ip_address": log.ip_address,
        }
        for log in page.items
    ]
    return page
