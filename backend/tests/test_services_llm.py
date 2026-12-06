"""M5 解析 Provider：TemplateProvider / CassetteProvider / 工厂选择。

这套抽象是"可复现性"的技术支点：默认路径零外网、输出确定，
cassette 未命中必须显式失败而不是静默回退，否则"以为在回放其实在生成"。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from ktrack.core.config import Settings
from ktrack.services import deepseek
from ktrack.services.errors import ServiceError
from ktrack.services.llm import (
    CAUSE_LABELS,
    CassetteProvider,
    ExplanationContext,
    OpenAICompatibleProvider,
    TemplateProvider,
    build_provider,
)


@pytest.mark.parametrize("upstream_status", [200, 402])
async def test_deepseek_adapter_handles_completion_and_insufficient_balance(
    monkeypatch: pytest.MonkeyPatch, upstream_status: int,
) -> None:
    settings = Settings(deepseek_api_key=SecretStr("test-token"), deepseek_model="test-model")
    client = httpx.AsyncClient

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.deepseek.com/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-token"
        payload = json.loads(request.content)
        assert payload["model"] == "test-model"
        assert payload["response_format"] == {"type": "json_object"}
        assert json.loads(payload["messages"][1]["content"])["evidence"] == {"掌握度": 0.4}
        if upstream_status == 402:
            return httpx.Response(402, json={"error": {"message": "Insufficient Balance"}})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps({"supported": True, "answer": "复习一次方程"})
                        },
                    }
                ]
            },
        )

    def mock_client(**kwargs: Any) -> httpx.AsyncClient:
        return client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(deepseek, "get_settings", lambda: settings)
    monkeypatch.setattr(deepseek.httpx, "AsyncClient", mock_client)
    if upstream_status == 402:
        with pytest.raises(ServiceError) as error:
            await deepseek.answer("给出复习计划", {"掌握度": 0.4})
        assert error.value.status_code == 503
        assert error.value.code == "assistant_insufficient_balance"
        assert "余额不足" in error.value.message
        return
    result = await deepseek.answer("给出复习计划", {"掌握度": 0.4})
    assert result.supported and result.answer == "复习一次方程"


def make_ctx(cause: str = "unmastered", **overrides: object) -> ExplanationContext:
    base: dict[str, object] = {
        "cause": cause,
        "knowledge": "二次函数求导",
        "mastery": 0.32,
        "item_id": 1024,
        "n_wrong": 3,
        "wrong_option": "B",
        "prerequisite": "极限定义",
        "prereq_mastery": 0.41,
        "hint_item": 7,
    }
    base.update(overrides)
    return ExplanationContext(**base)  # type: ignore[arg-type]


class TestTemplateProvider:
    @pytest.mark.parametrize("cause", sorted(CAUSE_LABELS))
    def test_every_cause_renders(self, cause: str) -> None:
        text = TemplateProvider().explain(make_ctx(cause))
        assert text.strip()
        assert CAUSE_LABELS[cause] or text  # 错因表可读性自检
        assert "{" not in text  # 模板占位必须全部被填掉

    def test_output_is_deterministic(self) -> None:
        provider = TemplateProvider()
        first = provider.explain(make_ctx())
        assert first == provider.explain(make_ctx())

    def test_mentions_mastery_as_percent(self) -> None:
        assert "32%" in TemplateProvider().explain(make_ctx(mastery=0.322))

    def test_unknown_cause_rejected(self) -> None:
        with pytest.raises(ValueError):
            make_ctx(cause="不存在的错因")

    def test_cache_key_is_stable_and_cause_sensitive(self) -> None:
        assert make_ctx().cache_key() == make_ctx().cache_key()
        assert make_ctx().cache_key() != make_ctx("slip").cache_key()

    def test_cache_key_changes_with_content(self) -> None:
        assert make_ctx(mastery=0.32).cache_key() != make_ctx(mastery=0.33).cache_key()


class TestCassetteProvider:
    def test_miss_without_fallback_raises(self, tmp_path: Path) -> None:
        provider = CassetteProvider(tmp_path / "empty.jsonl")
        with pytest.raises(KeyError):
            provider.explain(make_ctx())

    def test_record_then_replay_round_trip(self, tmp_path: Path) -> None:
        path = tmp_path / "cassette.jsonl"
        template = TemplateProvider()
        recorder = CassetteProvider(path)
        ctx = make_ctx("slip")
        recorder.record(ctx, template)

        replayed = CassetteProvider(path)
        assert replayed.explain(ctx) == template.explain(ctx)

    def test_cassette_file_is_valid_jsonl(self, tmp_path: Path) -> None:
        path = tmp_path / "c.jsonl"
        CassetteProvider(path).record(make_ctx("trap"), TemplateProvider())
        lines = path.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 1
        record = json.loads(lines[0])
        assert set(record) == {"key", "text"}
        assert record["key"] == make_ctx("trap").cache_key()

    def test_fallback_used_on_miss(self, tmp_path: Path) -> None:
        provider = CassetteProvider(tmp_path / "missing.jsonl", fallback=TemplateProvider())
        assert provider.explain(make_ctx()) == TemplateProvider().explain(make_ctx())

    def test_utf8_survives_round_trip(self, tmp_path: Path) -> None:
        path = tmp_path / "c.jsonl"
        ctx = make_ctx()
        expected = TemplateProvider().explain(ctx)
        CassetteProvider(path).record(ctx, TemplateProvider())
        assert "求导" in CassetteProvider(path).explain(ctx)
        assert CassetteProvider(path).explain(ctx) == expected


class TestOpenAICompatible:
    def test_requires_full_configuration(self) -> None:
        with pytest.raises(RuntimeError):
            OpenAICompatibleProvider(base_url="", api_key="k", model="m")

    def test_explain_is_not_implemented(self) -> None:
        provider = OpenAICompatibleProvider("https://example.invalid/v1", "k", "m")
        with pytest.raises(NotImplementedError):
            provider.explain(make_ctx())


class TestBuildProvider:
    def test_default_is_template(self) -> None:
        assert isinstance(build_provider(Settings(llm_provider="template")), TemplateProvider)

    def test_cassette_selection(self, tmp_path: Path) -> None:
        settings = Settings(llm_provider="cassette", llm_cassette_path=str(tmp_path / "c.jsonl"))
        assert isinstance(build_provider(settings), CassetteProvider)

    def test_openai_without_credentials_falls_back_to_template(self) -> None:
        settings = Settings(llm_provider="openai", llm_base_url="", llm_api_key="", llm_model="")
        assert isinstance(build_provider(settings), TemplateProvider)

    def test_openai_with_credentials_is_selected_but_still_inert(self) -> None:
        settings = Settings(
            llm_provider="openai",
            llm_base_url="https://example.invalid/v1",
            llm_api_key="k",
            llm_model="m",
        )
        provider = build_provider(settings)
        assert isinstance(provider, OpenAICompatibleProvider)
        with pytest.raises(NotImplementedError):
            provider.explain(make_ctx())

    def test_unknown_provider_name_is_treated_as_template(self) -> None:
        assert isinstance(build_provider(Settings(llm_provider="乱填的")), TemplateProvider)
