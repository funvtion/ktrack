"""接口冒烟测试。不连数据库：/healthz 与 /analytics/replay 都是纯计算端点。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ktrack.main import app

client = TestClient(app)


class TestHealth:
    def test_healthz_ok(self) -> None:
        response = client.get("/healthz")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        # 值取决于本机 .env，只断言这一项存在：复现验收要能看见解析层走的是哪档 Provider
        assert "llm_provider" in body

    def test_openapi_is_generated(self) -> None:
        assert client.get("/api/openapi.json").status_code == 200


class TestReplay:
    @pytest.mark.smoke
    def test_returns_full_trajectory(self) -> None:
        payload = {"observations": [[1, 1, 0], [0, 1, 1]]}
        body = client.post("/api/v1/analytics/replay", json=payload).json()
        assert body["n_students"] == 2
        assert body["n_steps"] == 3
        assert len(body["mastery_trajectory"]) == 4  # 含初始先验行
        assert len(body["final_mastery"]) == 2

    def test_single_correct_answer_matches_hand_computation(self) -> None:
        body = client.post("/api/v1/analytics/replay", json={"observations": [[1]]}).json()
        # 先验 0.3 → 后验 0.27/0.41 → 加学习转移 0.2
        assert body["final_mastery"][0] == pytest.approx(0.27 / 0.41 + (1 - 0.27 / 0.41) * 0.20)

    def test_mastery_stays_in_interval(self) -> None:
        observations = [[0, 1, 1, 0, 1] for _ in range(6)]
        body = client.post("/api/v1/analytics/replay", json={"observations": observations}).json()
        flat = [v for row in body["mastery_trajectory"] for v in row]
        assert all(0.0 <= v <= 1.0 for v in flat)

    @pytest.mark.parametrize(
        "payload",
        [
            {"observations": []},
            {"observations": [[]]},
            {"observations": [[1, 0], [1]]},
            {"observations": [[1, 2]]},
            {"observations": [[1, 0]], "params": {"p_guess": 2.0}},
            {"observations": [[1, 0]], "params": {"p_guess": 0.99, "p_slip": 0.01}},
        ],
    )
    def test_invalid_input_rejected_422(self, payload: dict) -> None:
        assert client.post("/api/v1/analytics/replay", json=payload).status_code == 422

    def test_same_input_twice_gives_same_output(self) -> None:
        payload = {"observations": [[1, 0, 0, 1, 1]]}
        first = client.post("/api/v1/analytics/replay", json=payload).json()
        second = client.post("/api/v1/analytics/replay", json=payload).json()
        assert first == second
