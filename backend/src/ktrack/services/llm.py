"""解析文本生成（M5）：Provider 抽象，默认零外网依赖。

三条实现：
    TemplateProvider   默认。错因类型 + 题目参数 → 模板渲染，输出结构化解析。确定性、可评测。
    CassetteProvider   从 JSONL 回放，键为请求哈希。用于把某次输出固化成回归基线。
    OpenAICompatible   预留。只有 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL 三项都设置时才可选用。

诚实表述：本项目文档一律写"架构预留 LLM 接入点"，不写"基于大模型"。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Protocol, runtime_checkable

CAUSE_LABELS: dict[str, str] = {
    "unmastered": "概念未掌握",
    "prerequisite_gap": "前驱知识缺失",
    "slip": "会而出错（粗心）",
    "lucky_guess": "猜对但未掌握",
    "trap": "落入题目陷阱",
    "calculation": "计算错误",
    "reading": "审题错误",
}

_TEMPLATES: dict[str, str] = {
    "unmastered": (
        "你在【{knowledge}】上尚未掌握：连续 {n_wrong} 次作答错误，掌握度估计已降至 {mastery:.0%}。"
        "建议先回到该知识点的定义与判定条件，重做基础题 {hint_item}，再回来做这道题。"
    ),
    "prerequisite_gap": (
        "这道题本身不难，卡点在它的前置知识点【{prerequisite}】——那里掌握度只有 {prereq_mastery:.0%}。"
        "先补前置，本题正确率会显著上升。"
    ),
    "slip": (
        "你在【{knowledge}】上掌握度为 {mastery:.0%}，属于会做但做错：本次答选的 {wrong_option} 是常见笔误点。"
        "订正时不需要重学概念，重点是做完后回读题干条件。"
    ),
    "lucky_guess": (
        "这次答对不具有参考价值：该知识点掌握度估计仅 {mastery:.0%}，答对更可能来自排除法。"
        "本题按错题对待，解析见下。"
    ),
    "trap": (
        "本题错误集中在陷阱项 {wrong_option}，它把【{knowledge}】的成立条件悄悄放宽了。"
        "判断时先确认适用前提，再套用结论。"
    ),
    "calculation": "订正【{knowledge}】时请分步写出计算过程，检查符号、单位和中间结果。",
    "reading": "先标出题干的已知条件和所求，再用【{knowledge}】逐项核对适用条件。",
}


@runtime_checkable
class ExplanationRequest(Protocol):
    """Provider 的输入。做成结构化对象是为了让请求哈希稳定。"""

    def cache_key(self) -> str: ...

    def template_vars(self) -> dict[str, object]: ...

    @property
    def cause(self) -> str: ...


class ExplanationContext:
    """ExplanationRequest 的默认实现。"""

    def __init__(
        self,
        *,
        cause: str,
        knowledge: str,
        mastery: float,
        item_id: int | str,
        wrong_option: str = "",
        prerequisite: str = "",
        prereq_mastery: float = 0.0,
        n_wrong: int = 1,
        hint_item: int = 0,
    ) -> None:
        if cause not in CAUSE_LABELS:
            raise ValueError(f"未知错因类型 {cause!r}，可选：{sorted(CAUSE_LABELS)}")
        self.cause = cause
        self.knowledge = knowledge
        self.mastery = mastery
        self.item_id = item_id
        self.wrong_option = wrong_option
        self.prerequisite = prerequisite
        self.prereq_mastery = prereq_mastery
        self.n_wrong = n_wrong
        self.hint_item = hint_item

    def template_vars(self) -> dict[str, object]:
        return {
            "knowledge": self.knowledge,
            "mastery": self.mastery,
            "wrong_option": self.wrong_option or "该选项",
            "prerequisite": self.prerequisite or "前置知识点",
            "prereq_mastery": self.prereq_mastery,
            "n_wrong": self.n_wrong,
            "hint_item": self.hint_item or self.item_id,
        }

    def cache_key(self) -> str:
        payload = json.dumps(
            {"cause": self.cause, **self.template_vars()},
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class LLMProvider(Protocol):
    def explain(self, request: ExplanationContext) -> str: ...


class TemplateProvider:
    """默认实现：纯模板渲染，输出长度与措辞稳定，因此能进 pytest 做退化检测。"""

    def explain(self, request: ExplanationContext) -> str:
        return _TEMPLATES[request.cause].format(**request.template_vars())


class CassetteProvider:
    """从 JSONL 回放：每行 {"key": "<请求哈希>", "text": "..."}。

    未命中时不静默降级——抛异常，避免"以为在回放其实在生成"这种不可复现状态。
    """

    def __init__(self, path: Path, fallback: LLMProvider | None = None) -> None:
        self._path = Path(path)
        self._fallback = fallback
        self._entries: dict[str, str] = {}
        if self._path.exists():
            with self._path.open(encoding="utf-8") as fp:
                for line in fp:
                    line = line.strip()
                    if not line:
                        continue
                    record = json.loads(line)
                    self._entries[record["key"]] = record["text"]

    def explain(self, request: ExplanationContext) -> str:
        key = request.cache_key()
        text = self._entries.get(key)
        if text is None:
            if self._fallback is not None:
                return self._fallback.explain(request)
            raise KeyError(f"磁带未命中 key={key[:12]}…（{self._path}）")
        return text

    def contains(self, request: ExplanationContext) -> bool:
        return request.cache_key() in self._entries

    def record(self, request: ExplanationContext, provider: LLMProvider) -> None:
        """录制：把 provider 的输出固化进磁带，供以后回归。"""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        text = provider.explain(request)
        self._entries[request.cache_key()] = text
        with self._path.open("a", encoding="utf-8") as fp:
            fp.write(
                json.dumps({"key": request.cache_key(), "text": text}, ensure_ascii=False) + "\n"
            )


class OpenAICompatibleProvider:
    """预留接入点。本项目的验收与演示一律不依赖它。"""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 8.0) -> None:
        if not (base_url and api_key and model):
            raise RuntimeError("OpenAICompatibleProvider 需要 base_url/api_key/model 三项齐备")
        self._base_url = base_url
        self._api_key = api_key
        self._model = model
        self._timeout = timeout

    def explain(self, request: ExplanationContext) -> str:  # pragma: no cover - 需外网
        raise NotImplementedError(
            "未接入真实 LLM：按方案 5.4，6 周内使用 TemplateProvider/CassetteProvider 保证可复现"
        )


def build_provider(settings: object) -> LLMProvider:
    """由配置决定 Provider；缺省安全，任何异常都回落到 TemplateProvider。"""
    provider = str(getattr(settings, "llm_provider", "template")).lower()
    if provider == "cassette":
        return CassetteProvider(
            Path(
                str(getattr(settings, "llm_cassette_path", "models/cassettes/explanations.jsonl"))
            ),
            fallback=TemplateProvider(),
        )
    if provider == "openai":
        base = str(getattr(settings, "llm_base_url", "") or "")
        key = str(getattr(settings, "llm_api_key", "") or "")
        model = str(getattr(settings, "llm_model", "") or "")
        if base and key and model:
            return OpenAICompatibleProvider(base, key, model)
        return TemplateProvider()
    return TemplateProvider()
