"""/api/v1 路由。

W0 只放两个真实端点：健康检查与整班序列重放（压测场景 3 的靶子）。
其余 M1–M6 端点按需求池逐条补，每条 PR 的提交信息带 [REQ-Mx-nnn]。
"""

from __future__ import annotations

import numpy as np
from fastapi import APIRouter, HTTPException

from ..engine.bkt import BKTParams, predict_correct, replay_matrix
from . import (
    admin,
    auth,
    classes,
    courses,
    knowledge_points,
    learning,
    m4,
    prerequisites,
    publications,
    question_requests,
    questions,
    study_assistant,
    teaching,
    test_drafts,
    tests,
    timetable,
)
from .schemas import ReplayIn, ReplayOut

router = APIRouter()
router.include_router(auth.router)
router.include_router(admin.router)
router.include_router(classes.router)
router.include_router(courses.router)
router.include_router(knowledge_points.router)
router.include_router(learning.router)
router.include_router(m4.router)
router.include_router(questions.router)
router.include_router(question_requests.router)
router.include_router(test_drafts.router)
router.include_router(publications.router)
router.include_router(tests.router)
router.include_router(prerequisites.router)
router.include_router(teaching.router)
router.include_router(study_assistant.router)
router.include_router(timetable.router)


@router.post("/analytics/replay", response_model=ReplayOut, summary="整班知识追踪重放")
def replay(payload: ReplayIn) -> ReplayOut:
    """CPU 密集端点：py-spy 热点定位 → numpy 向量化 → 复测，闭环证据来自这里。"""
    try:
        payload.validate_shape()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        params: BKTParams = payload.params.to_bkt()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    observations = np.asarray(payload.observations, dtype=np.float64).T  # (T, N)
    trajectory = replay_matrix(params, observations)
    final = trajectory[-1]
    return ReplayOut(
        n_students=observations.shape[1],
        n_steps=observations.shape[0],
        mastery_trajectory=[[round(float(v), 6) for v in row] for row in trajectory],
        final_mastery=[round(float(v), 6) for v in final],
        next_p_correct=[round(float(predict_correct(v, params)), 6) for v in final],
    )
