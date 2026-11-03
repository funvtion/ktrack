"""知识追踪算法层。

设计约束（进 CI 门禁，见 tests/test_engine_purity.py）：
本包内任何模块不得 import fastapi / sqlalchemy / redis 等 Web 与 ORM 依赖，
因此 `make eval`、profile、单测都可以脱离服务直接运行。
"""

from .bkt import BKTParams, posterior, predict_correct, replay_matrix, update_once
from .evaluate import baseline_predictions, bkt_predictions, compare_models, log_loss, rmse, roc_auc
from .knowledge_graph import descendant_closure, find_prerequisite_cycle_path, prerequisite_closure
from .mastery import MasterySnapshot, classify, snapshot
from .recommend import CandidateItem, recommend_next

__all__ = [
    "BKTParams",
    "predict_correct",
    "posterior",
    "update_once",
    "replay_matrix",
    "snapshot",
    "MasterySnapshot",
    "classify",
    "recommend_next",
    "CandidateItem",
    "prerequisite_closure",
    "descendant_closure",
    "find_prerequisite_cycle_path",
    "roc_auc",
    "rmse",
    "log_loss",
    "bkt_predictions",
    "baseline_predictions",
    "compare_models",
]
