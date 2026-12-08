"""Manual open log list routes (operator/admin)."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.middleware.auth import require_operator
from api.app.models.manual_open_log import ManualOpenLog
from api.app.models.user import User
from api.app.schemas.manual_open_log import ManualOpenLogListItem
from api.app.utils.pagination import PaginatedList, PaginationParams, paginated_list
from api.database import get_db
from shared.logging import get_logger

logger = get_logger("manual_open_log_routes")

router = APIRouter(prefix="/manual-open-logs", tags=["Manual Open Logs"])


@router.get("", response_model=PaginatedList)
async def list_manual_open_logs(
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_operator),
) -> PaginatedList:
    """List manual open logs."""
    stmt = select(ManualOpenLog).order_by(ManualOpenLog.created_at.desc())
    result = await paginated_list(db, stmt, skip=pagination.skip, limit=pagination.limit)
    users = await db.execute(
        select(User.id, User.full_name, User.username).where(
            User.id.in_({item.opened_by for item in result.items})
        )
    )
    names = {uid: full or uname for uid, full, uname in users.all()}
    result.items = [
        ManualOpenLogListItem.model_validate(item, opened_by_name=names.get(item.opened_by))
        for item in result.items
    ]
    return result
