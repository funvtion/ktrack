"""接口出入参模型（Pydantic v2）。

字段命名与前端 TS 类型一一对应，由 docs/04 接口清单引用。
M1（认证/班级）与 M3（题库/组卷）schema 适配组长 W1 冻结模型（UUID 主键、
Question 单知识点外键、options/correct_answer 为 JSON dict）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from ..engine.bkt import BKTParams


class ParamsIn(BaseModel):
    p_init: float = Field(0.30, ge=0.0, le=1.0)
    p_learn: float = Field(0.20, ge=0.0, le=1.0)
    p_guess: float = Field(0.20, ge=0.0, le=1.0)
    p_slip: float = Field(0.10, ge=0.0, le=1.0)
    p_forget: float = Field(0.00, ge=0.0, le=1.0)

    def to_bkt(self) -> BKTParams:
        return BKTParams(
            p_init=self.p_init,
            p_learn=self.p_learn,
            p_guess=self.p_guess,
            p_slip=self.p_slip,
            p_forget=self.p_forget,
        )


class ReplayIn(BaseModel):
    """整班序列重放：observations[学生][作答步]，取值 0/1。"""

    observations: list[list[int]] = Field(min_length=1)
    params: ParamsIn = Field(default_factory=ParamsIn)

    def validate_shape(self) -> None:
        lengths = {len(seq) for seq in self.observations}
        if len(lengths) != 1:
            raise ValueError("所有学生的序列长度必须一致")
        if lengths == {0}:
            raise ValueError("序列长度需大于 0")
        for seq in self.observations:
            for value in seq:
                if value not in (0, 1):
                    raise ValueError("observations 只能取 0 或 1")


class ReplayOut(BaseModel):
    n_students: int
    n_steps: int
    mastery_trajectory: list[list[float]]
    final_mastery: list[float]
    next_p_correct: list[float]


# ================================================================ M1 认证与班级


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_]+$")
    password: str = Field(min_length=8, max_length=72)
    display_name: str = Field(min_length=1, max_length=80)


class LoginIn(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


class TokenPairOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshIn(BaseModel):
    refresh_token: str


class UserOut(BaseModel):
    id: UUID
    username: str
    display_name: str
    roles: list[str]
    classes: list[dict]


class RoleAssignIn(BaseModel):
    role: str = Field(pattern=r"^(student|teacher|admin)$")


class ClassCreateIn(BaseModel):
    course_id: UUID
    name: str = Field(min_length=1, max_length=80)


class ClassOut(BaseModel):
    id: UUID
    course_id: UUID
    teacher_id: UUID
    name: str
    invite_code: str  # REQ-M1-005：建班即生成初始邀请码（评审 P2-13）


class ClassSummaryOut(BaseModel):
    """班级列表项（C 的 ``ClassGroup``）：按当前用户权限范围返回。"""

    id: UUID
    course_id: UUID
    course_name: str
    teacher_id: UUID
    teacher_name: str
    name: str
    member_count: int
    created_at: datetime


class JoinClassIn(BaseModel):
    code: str = Field(min_length=6, max_length=6)


class InviteCodeOut(BaseModel):
    code: str
    class_id: UUID
    expires_at: str
    is_active: bool


class ClassInviteCodeOut(InviteCodeOut):
    class_name: str


class ClassMemberOut(BaseModel):
    user_id: UUID
    username: str
    display_name: str
    joined_at: datetime
    avg_mastery: float | None


# ================================================================ A 授课权限基础（只读）


class CourseTeacherOut(BaseModel):
    teacher_id: UUID
    display_name: str


class ClassTeacherOut(BaseModel):
    teacher_id: UUID
    display_name: str


class ClassTeacherAddIn(BaseModel):
    teacher_id: UUID


class TeachingCourseOut(BaseModel):
    course_id: UUID
    code: str
    name: str
    semester: str


# ================================================================ M3 题库与组卷

QUESTION_TYPE_PATTERN = r"^(single_choice|multiple_choice|true_false|fill_blank)$"


class QuestionIn(BaseModel):
    course_id: UUID
    knowledge_point_id: UUID
    code: str = Field(min_length=1, max_length=40)
    question_type: str = Field(pattern=QUESTION_TYPE_PATTERN)
    stem: str = Field(min_length=1)
    options: dict | None = None
    correct_answer: dict
    difficulty: int = Field(ge=1, le=5)


class QuestionUpdateIn(BaseModel):
    knowledge_point_id: UUID
    code: str = Field(min_length=1, max_length=40)
    question_type: str = Field(pattern=QUESTION_TYPE_PATTERN)
    stem: str = Field(min_length=1)
    options: dict | None = None
    correct_answer: dict
    difficulty: int = Field(ge=1, le=5)


class QuestionOut(BaseModel):
    """教师视角：包含正确答案与全部状态。"""

    id: UUID
    course_id: UUID
    knowledge_point_id: UUID
    code: str
    question_type: str
    stem: str
    options: dict | None
    correct_answer: dict
    difficulty: int
    status: str
    created_at: str


class StudentQuestionOut(BaseModel):
    """学生视角：不含答案；服务端保证只返回已发布题（评审 P1-1）。"""

    id: UUID
    course_id: UUID
    knowledge_point_id: UUID
    code: str
    question_type: str
    stem: str
    options: dict | None
    difficulty: int
    status: str
    created_at: str


class QuestionListOut(BaseModel):
    items: list[QuestionOut]
    total: int
    page: int
    page_size: int


class StudentQuestionListOut(BaseModel):
    items: list[StudentQuestionOut]
    total: int
    page: int
    page_size: int


class QuestionStatusIn(BaseModel):
    """题目状态转换：draft→published（发布）、draft/published→retired（停用）。"""

    status: str = Field(pattern=r"^(published|retired)$")


class DifficultyQuota(BaseModel):
    difficulty: int = Field(ge=1, le=5)
    count: int = Field(ge=1)


class TestGenerateIn(BaseModel):
    knowledge_point_id: UUID
    difficulty_quotas: list[DifficultyQuota] = Field(min_length=1)


class PrerequisiteCreateIn(BaseModel):
    prerequisite_id: UUID


class PrerequisiteEdgeIn(BaseModel):
    knowledge_point_id: UUID
    prerequisite_id: UUID


class PrerequisiteBatchIn(BaseModel):
    # Validate each edge in request order after whole-request validation.
    edges: list[Any] = Field(json_schema_extra={"items": PrerequisiteEdgeIn.model_json_schema()})


class M2ErrorDetails(BaseModel):
    cycle_path: list[UUID] | None = None
    errors: list[dict] | None = None
    line: int | None = None
    reason: str | None = None
    edge_index: int | None = None
    received: int | None = None


class M2ErrorBody(BaseModel):
    code: str
    message: str
    details: M2ErrorDetails = Field(default_factory=M2ErrorDetails)


class M2ErrorOut(BaseModel):
    error: M2ErrorBody


class PrerequisiteOut(BaseModel):
    course_id: UUID
    knowledge_point_id: UUID
    prerequisite_id: UUID


class PrerequisiteBatchOut(BaseModel):
    course_id: UUID
    created_count: int
    edges: list[PrerequisiteOut]


class GeneratedQuestionOut(BaseModel):
    id: UUID
    code: str
    question_type: str
    stem: str
    options: dict | None
    difficulty: int


class TestGenerateOut(BaseModel):
    questions: list[GeneratedQuestionOut]
    total_count: int
    conflict_reason: str | None = None


class TestCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    question_ids: list[UUID] = Field(min_length=1)
    total_score: int = Field(default=100, ge=1)


class TestQuestionOut(BaseModel):
    id: UUID
    question_id: UUID
    position: int
    score: int
    code: str
    question_type: str
    stem: str


class TestOut(BaseModel):
    id: UUID
    title: str
    total_score: int
    question_count: int
    status: str
    questions: list[TestQuestionOut]


class ImportErrorRow(BaseModel):
    row: int
    error: str


class ImportResultOut(BaseModel):
    total: int
    created: int
    errors: list[ImportErrorRow]
    # M4：教师走申请时回传 pending 申请标识（管理员直接导入时这两项为 null）
    request_id: UUID | None = None
    status: str | None = None


class StatsOut(BaseModel):
    knowledge_point_id: UUID
    knowledge_point_name: str
    by_difficulty: dict[str, int]
    by_type: dict[str, int]


# --- M2 课程与知识点管理（A，2026-11-19 功能包） ---


class CourseListItemOut(BaseModel):
    id: UUID
    code: str
    name: str
    semester: str
    owner_id: UUID
    owner_name: str


class CourseListOut(BaseModel):
    items: list[CourseListItemOut]
    total: int
    page: int
    page_size: int


class CourseDetailOut(CourseListItemOut):
    knowledge_point_count: int
    question_count: int
    class_count: int
    created_at: datetime
    updated_at: datetime


class CourseCreateIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    semester: str = Field(min_length=1, max_length=32)


class CourseUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    semester: str | None = Field(default=None, min_length=1, max_length=32)


class KnowledgePointNodeOut(BaseModel):
    id: UUID
    code: str
    name: str
    parent_id: UUID | None
    sort_order: int
    description: str
    mastery: float | None = None
    children: list[KnowledgePointNodeOut] = Field(default_factory=list)


class KnowledgePointTreeOut(BaseModel):
    course_id: UUID
    nodes: list[KnowledgePointNodeOut]


class KnowledgePointItemOut(BaseModel):
    id: UUID
    code: str
    name: str
    parent_id: UUID | None
    sort_order: int
    description: str
    mastery: float | None = None


class KnowledgePointSearchOut(BaseModel):
    items: list[KnowledgePointItemOut]
    total: int


class PrerequisiteRefOut(BaseModel):
    id: UUID
    code: str
    name: str


class KnowledgePointPrerequisitesOut(BaseModel):
    knowledge_point_id: UUID
    items: list[PrerequisiteRefOut]


class KnowledgePointCreateIn(BaseModel):
    course_id: UUID
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    sort_order: int = 0
    parent_id: UUID | None = None


class KnowledgePointUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    sort_order: int | None = None
    parent_id: UUID | None = None


KnowledgePointNodeOut.model_rebuild()

# --- M4 题库变更申请与题目版本（A，2026-11-23 功能包） ---


class QuestionRequestCreateIn(BaseModel):
    """教师提交变更申请。基准二选一：版本号或内容摘要（契约 3.1）。"""

    course_id: UUID
    request_type: str
    target_question_id: UUID | None = None
    base_version_no: int | None = Field(default=None, ge=1)
    base_content_hash: str | None = Field(default=None, min_length=64, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)
    # 契约 3.9 的导入申请把行数组放在顶层；与 payload.rows 二者等价
    rows: list[dict[str, Any]] | None = None


class QuestionRequestOut(BaseModel):
    id: UUID
    course_id: UUID
    requester_id: UUID
    request_type: str
    status: str
    target_question_id: UUID | None
    base_version_no: int | None
    base_content_hash: str | None
    payload: dict[str, Any]
    result_question_id: UUID | None
    reviewer_id: UUID | None
    reviewed_at: str | None
    reject_reason: str | None
    created_at: str
    updated_at: str | None
    # 批准响应附加字段（其他状态为 null / 空列表）
    result_version_no: int | None = None
    created_question_ids: list[UUID] = Field(default_factory=list)
    # import_batch 申请的校验摘要（契约 3.9）；其他类型为 null
    row_count: int | None = None
    content_hash: str | None = None


class QuestionRequestApproveOut(BaseModel):
    """批准响应（契约 3.1/3.9 字段全集）。"""

    request_id: UUID
    status: str
    result_question_id: UUID | None
    result_version_no: int | None
    question_content_hash: str | None
    question_status: str | None
    created_question_ids: list[UUID] = Field(default_factory=list)
    created_count: int = 0


class QuestionRequestListOut(BaseModel):
    items: list[QuestionRequestOut]
    total: int
    page: int
    page_size: int


class QuestionRequestRejectIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class QuestionVersionOut(BaseModel):
    """版本行只暴露摘要与变更字段，不外泄题干/答案内容。"""

    version_no: int
    content_hash: str
    changed_fields: list[str]
    source_request_id: UUID | None
    created_by: UUID
    created_at: str


class QuestionVersionListOut(BaseModel):
    question_id: UUID
    base_version_no: int | None
    current_content_hash: str
    items: list[QuestionVersionOut]


class QuestionRequestBaselineOut(QuestionOut):
    content_hash: str


# ---------------------------------------------------------------- M4 草稿与发布


class DraftItemIn(BaseModel):
    """草稿项入参：来源题 + 预览时拿到的摘要 + 分值（契约 3.3）。"""

    source_question_id: UUID
    expected_content_hash: str = Field(min_length=1, max_length=128)
    score: float = Field(gt=0)


class DraftPreviewIn(BaseModel):
    course_id: UUID
    quota_spec: dict[str, Any]


class DraftPreviewItemOut(BaseModel):
    source_question_id: UUID
    source_version_no: int | None
    content_hash: str
    question_type: str
    stem: str
    options: dict[str, Any] | None
    correct_answer: dict[str, Any]
    difficulty: int
    knowledge_point_id: UUID


class DraftPreviewOut(BaseModel):
    items: list[DraftPreviewItemOut]
    total_count: int
    conflict_reason: str | None
    shortfalls: list[dict[str, Any]] = Field(default_factory=list)


class DraftCreateIn(BaseModel):
    course_id: UUID
    title: str = Field(min_length=1, max_length=200)
    quota_spec: dict[str, Any] | None = None
    items: list[DraftItemIn] = Field(min_length=1)


class DraftUpdateIn(BaseModel):
    expected_revision: int = Field(ge=0)
    title: str | None = Field(default=None, max_length=200)
    quota_spec: dict[str, Any] | None = None
    items: list[DraftItemIn] = Field(min_length=1)


class DraftItemOut(BaseModel):
    item_id: UUID
    position: int
    source_question_id: UUID
    base_version_no: int | None
    base_content_hash: str
    question_type: str
    stem: str
    options: dict[str, Any] | None
    correct_answer: dict[str, Any]
    difficulty: int
    knowledge_point_id: UUID
    score: str


class DraftSummaryOut(BaseModel):
    id: UUID
    course_id: UUID
    title: str
    status: str
    revision: int
    question_count: int
    total_score: str


class DraftOut(DraftSummaryOut):
    quota_spec: dict[str, Any] | None
    items: list[DraftItemOut]


class DraftListOut(BaseModel):
    items: list[DraftSummaryOut]
    total: int
    page: int
    page_size: int


class DraftDiffEntryOut(BaseModel):
    item_id: UUID
    position: int
    source_question_id: UUID
    kind: str
    changed_fields: list[str] = Field(default_factory=list)
    base: dict[str, Any]
    current: dict[str, Any] | None


class DraftDiffOut(BaseModel):
    draft_id: UUID
    revision: int
    has_changes: bool
    items: list[DraftDiffEntryOut]


class DraftSyncIn(BaseModel):
    expected_revision: int = Field(ge=0)
    resolution: str = Field(pattern=r"^refresh$")
    item_ids: list[UUID] | None = None


class DraftSyncOut(BaseModel):
    draft_id: UUID
    revision: int
    resolution: str
    affected_count: int


class PublicationCreateIn(BaseModel):
    """发布请求：草稿版本 + 目标班（契约 3.5）。"""

    draft_id: UUID
    expected_revision: int = Field(ge=0)
    class_ids: list[UUID] = Field(min_length=1)


class PublicationTargetOut(BaseModel):
    class_id: UUID
    class_name: str | None


class PublicationOut(BaseModel):
    id: UUID
    course_id: UUID
    title: str
    version_no: int
    question_count: int
    total_score: str
    grading_version: str
    content_hash: str
    published_at: datetime
    targets: list[PublicationTargetOut]


class PublicationSummaryOut(BaseModel):
    id: UUID
    title: str
    version_no: int
    question_count: int
    total_score: str
    published_at: datetime
    ended_at: datetime | None = None
    target_count: int


class PublicationListOut(BaseModel):
    items: list[PublicationSummaryOut]
    total: int
    page: int
    page_size: int


class PublicationPublisherOut(BaseModel):
    id: UUID
    display_name: str | None


class PublicationDetailItemOut(BaseModel):
    item_id: UUID
    position: int
    question_type: str
    stem: str
    options: dict[str, Any] | None
    correct_answer: dict[str, Any]
    knowledge_point_id: UUID
    difficulty: int
    score: str


class PublicationDetailOut(BaseModel):
    id: UUID
    course_id: UUID
    title: str
    version_no: int
    publisher: PublicationPublisherOut
    published_at: datetime
    ended_at: datetime | None = None
    can_end: bool = False
    question_count: int
    total_score: str
    grading_version: str
    targets: list[PublicationTargetOut]
    items: list[PublicationDetailItemOut]


class StudentPublicationItemOut(BaseModel):
    """提交前学生可见题目：**刻意不含** ``correct_answer`` / ``explanation``。"""

    item_id: UUID
    position: int
    question_type: str
    stem: str
    options: dict[str, Any] | None
    score: str


class StudentPublicationSummaryOut(BaseModel):
    publication_id: UUID
    title: str
    course_id: UUID
    version_no: int
    published_at: datetime
    ended_at: datetime | None = None
    question_count: int
    total_score: str
    submitted: bool
    can_submit: bool
    # B 已提交时的成绩记录标识（A 只透传，不含答案）；未提交为 null
    attempt_id: UUID | None = None


class StudentPublicationListOut(BaseModel):
    items: list[StudentPublicationSummaryOut]
    total: int
    page: int
    page_size: int


class StudentPublicationOut(BaseModel):
    publication_id: UUID
    title: str
    course_id: UUID
    version_no: int
    question_count: int
    total_score: str
    submitted: bool
    can_submit: bool
    ended_at: datetime | None = None
    attempt_id: UUID | None = None
    items: list[StudentPublicationItemOut]
