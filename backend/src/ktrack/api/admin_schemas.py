"""管理员基础管理 DTO；不复用包含口令散列的 ORM 对象。"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

Role = Literal["student", "teacher", "admin"]


class AdminUserOut(BaseModel):
    id: UUID
    username: str
    display_name: str
    roles: list[Role]
    classes: list[str]
    is_active: bool
    created_at: datetime


class AdminUserPage(BaseModel):
    items: list[AdminUserOut]
    total: int
    page: int
    page_size: int


class AdminStatsOut(BaseModel):
    user_count: int
    student_count: int
    teacher_count: int
    admin_count: int
    course_count: int
    knowledge_point_count: int
    class_count: int
    question_count: int
    attempt_count: None = None
    avg_mastery: None = None
    active_today: None = None
    generated_at: datetime


class AdminAuditOut(BaseModel):
    id: int
    actor_id: UUID | None
    actor_name: str
    actor_role: Role | Literal["system"] | None
    action: str
    object_type: str
    object_id: str | None
    result: Literal["success", "failure"] | None
    detail: str
    created_at: datetime


class AdminAuditPage(BaseModel):
    items: list[AdminAuditOut]
    total: int
    page: int
    page_size: int
