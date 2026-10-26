"""持久层公开入口。导入 models 以确保 Alembic 能看到全部表。"""

from .base import Base, get_engine, get_session, get_session_factory
from .models import (
    Attempt,
    AuditLog,
    ClassGroup,
    ClassMember,
    Course,
    ExplanationCache,
    InviteCode,
    KnowledgePoint,
    MasterySnapshot,
    Question,
    Recommendation,
    Test,
    TestQuestion,
    User,
    UserRole,
    WrongQuestion,
)

__all__ = [
    "Attempt",
    "AuditLog",
    "Base",
    "ClassGroup",
    "ClassMember",
    "Course",
    "ExplanationCache",
    "InviteCode",
    "KnowledgePoint",
    "MasterySnapshot",
    "Question",
    "Recommendation",
    "Test",
    "TestQuestion",
    "User",
    "UserRole",
    "WrongQuestion",
    "get_engine",
    "get_session",
    "get_session_factory",
]
