"""接口出入参模型（Pydantic v2）。

字段命名与前端 TS 类型一一对应，由 docs/04 接口清单引用。
"""

from __future__ import annotations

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
