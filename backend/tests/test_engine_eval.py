"""评测指标与 BKT/基线对比。AUC 实现正确性是答辩表的命门，单独测。"""

from __future__ import annotations

import numpy as np
import pytest

from ktrack.engine.bkt import BKTParams
from ktrack.engine.evaluate import (
    baseline_predictions,
    bkt_predictions,
    compare_models,
    log_loss,
    rmse,
    roc_auc,
)


class TestRocAuc:
    def test_perfect_separation_is_one(self) -> None:
        assert roc_auc([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9]) == pytest.approx(1.0)

    def test_perfect_inversion_is_zero(self) -> None:
        assert roc_auc([0, 0, 1, 1], [0.9, 0.8, 0.2, 0.1]) == pytest.approx(0.0)

    def test_all_tied_scores_is_half(self) -> None:
        # 并列必须取平均秩，否则实现会给出 0.0 或 1.0 的假结论
        assert roc_auc([0, 1, 0, 1], [0.5, 0.5, 0.5, 0.5]) == pytest.approx(0.5)

    def test_manual_case_with_ties(self) -> None:
        # 正例得分 [0.6,0.6,0.2]，负例 [0.6,0.4]：并列按 0.5 计入
        auc = roc_auc([1, 1, 0, 1, 0], [0.6, 0.6, 0.6, 0.2, 0.4])
        assert auc == pytest.approx((0.5 + 0.5 + 1.0 + 0.0 + 1.0) / 6.0)

    def test_degenerate_single_class_rejected(self) -> None:
        with pytest.raises(ValueError):
            roc_auc([1, 1, 1], [0.9, 0.5, 0.7])


class TestPointMetrics:
    def test_rmse_hand_computed(self) -> None:
        assert rmse([1, 0], [1, 1]) == pytest.approx(np.sqrt(0.5))

    def test_rmse_zero_when_perfect(self) -> None:
        assert rmse([0.2, 0.8], [0.2, 0.8]) == pytest.approx(0.0)

    def test_log_loss_hand_computed(self) -> None:
        assert log_loss([1], [1.0]) == pytest.approx(0.0, abs=1e-8)
        assert log_loss([1], [0.5]) == pytest.approx(float(np.log(2.0)))

    def test_log_loss_clips_extremes(self) -> None:
        assert np.isfinite(log_loss([1, 0], [1.0, 0.0]))


class TestPredictors:
    PARAMS = BKTParams()

    def test_shapes_cover_every_step(self) -> None:
        obs = np.array([1.0, 0.0, 1.0, 1.0])
        pred, label = bkt_predictions(obs, self.PARAMS)
        assert pred.shape == (4,) and label.shape == (4,)
        assert np.array_equal(label, obs)

    def test_bkt_first_prediction_is_prior_likelihood(self) -> None:
        obs = np.array([1.0, 0.0])
        pred, _ = bkt_predictions(obs, self.PARAMS)
        assert pred[0] == pytest.approx(0.30 * 0.90 + 0.70 * 0.20)

    def test_baseline_matches_window_mean(self) -> None:
        obs = np.array([1.0, 1.0, 0.0, 1.0])
        pred, _ = baseline_predictions(obs, window=2)
        assert pred[0] == pytest.approx(0.5)  # 无历史，平滑取 0.5
        assert pred[2] == pytest.approx(0.75)  # 只看 [1,1] → (2+1)/(2+2)

    def test_baseline_within_unit_interval(self) -> None:
        rng = np.random.default_rng(3)
        obs = rng.integers(0, 2, size=40).astype(float)
        pred, _ = baseline_predictions(obs)
        assert np.all((pred >= 0.0) & (pred <= 1.0))


class TestCompareModels:
    def test_bkt_beats_naive_baseline_on_synthetic_sequences(self) -> None:
        """答辩核心论点的自动化守护：BKT 的 AUC 必须高于滑动窗口基线。

        这一条如果被后续改动弄坏，说明参数映射或评测协议被改错了。
        """
        from ktrack.engine.dataset import SyntheticConfig, generate

        ds = generate(SyntheticConfig(n_students=120, n_steps=40, seed=20261006))
        rows = compare_models(ds.correct, params=BKTParams())
        by_model = {row.model: row for row in rows}
        bkt = next(row for name, row in by_model.items() if name == "BKT")
        baseline = next(row for name, row in by_model.items() if name != "BKT")
        assert bkt.n_samples == baseline.n_samples
        assert bkt.auc > baseline.auc, f"BKT {bkt.auc} 未超过基线 {baseline.auc}"
        assert bkt.rmse < baseline.rmse

    def test_returns_two_rows_with_same_sample_count(self) -> None:
        rng = np.random.default_rng(1)
        obs = rng.integers(0, 2, size=(10, 8)).astype(float)
        rows = compare_models(obs)
        assert len(rows) == 2
        assert rows[0].n_samples == rows[1].n_samples == 10 * 8


class TestEvalCsv:
    def test_written_with_bom_and_all_rows(self, tmp_path) -> None:
        from ktrack.engine.evaluate import write_eval_csv

        rng = np.random.default_rng(2)
        obs = rng.integers(0, 2, size=(6, 4)).astype(float)
        path = write_eval_csv(compare_models(obs), tmp_path / "eval.csv")

        raw = path.read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf"), "带 BOM 才能让 Excel 正确显示中文表头"
        lines = path.read_text(encoding="utf-8-sig").strip().splitlines()
        assert len(lines) == 3  # 表头 + BKT + 基线
        assert lines[0].startswith("model,auc,rmse,log_loss,n_samples,params")

    def test_rereading_the_csv_keeps_auc_within_unit_interval(self, tmp_path) -> None:
        import csv as csv_module

        from ktrack.engine.evaluate import write_eval_csv

        rng = np.random.default_rng(3)
        obs = rng.integers(0, 2, size=(8, 5)).astype(float)
        path = write_eval_csv(compare_models(obs), tmp_path / "eval.csv")
        with path.open(encoding="utf-8-sig", newline="") as fp:
            rows = list(csv_module.DictReader(fp))
        assert len(rows) == 2
        for row in rows:
            assert 0.0 <= float(row["auc"]) <= 1.0
            assert float(row["rmse"]) >= 0.0
