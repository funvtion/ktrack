# models/ —— AI 解析产物的存放处

这个目录里的东西**全部是可读、可回放、可 diff 的文本**，没有权重、没有向量、没有外网依赖。

## 为什么在这里放"模型"目录

KTrack 的 AI 内核是 **BKT（贝叶斯知识追踪）**，它是一个有闭式更新式的概率模型，
参数由题目难度先验给定，不需要训练，因此**没有 `.pt`/`.safetensors` 这类权重文件**
（模型与推导见 `docs/05-算法设计与模型评测.md`）。

`models/` 存放的是 **M5 错题解析** 这一层的产物：把某一次生成的解析文本固化成"磁带"，
用于回归测试和演示复现。

## 三档 Provider

`backend/src/ktrack/services/llm.py` 提供三个实现，由 `.env` 的 `LLM_PROVIDER` 选择：

| 取值 | 实现 | 用途 | 是否需要网络 |
| --- | --- | --- | --- |
| `template`（默认） | `TemplateProvider` | 错因类型 + 参数 → 模板渲染。确定性输出，答辩演示与 pytest 断言都走这条 | 否 |
| `cassette` | `CassetteProvider` | 从 `cassettes/explanations.jsonl` 按请求哈希回放 | 否 |
| `openai` | `OpenAICompatibleProvider` | **预留接入点**，未实现（`explain` 抛 `NotImplementedError`） | —— |

> 文档表述纪律：对外一律写"架构预留 LLM 接入点"，不写"基于大模型"。

## 磁带格式

JSONL，一行一条：

```json
{"key": "<sha256>", "text": "你在【二次函数的单调性】上尚未掌握：……"}
```

`key` 是 `ExplanationContext.cache_key()` 的结果，即
`sha256(json.dumps({"cause": …, **template_vars()}, sort_keys=True, ensure_ascii=False))`。
`sort_keys=True` 是刻意的：字典插入顺序不影响键值，否则同一请求在不同代码路径下会算出不同键。

**未命中不降级**（`fallback=None` 时抛 `KeyError`）。这条设计是为了复现性：
"以为在回放、其实在现场生成"是最难查的一种不可复现，宁可当场失败。
`.env` 里 `LLM_PROVIDER=cassette` 走的是带 `TemplateProvider` 兜底的构造，
而回归测试里断言的是无兜底的那一条路径，两者不要混淆。

## 录制与回放

```bash
# 录制：把当前 Provider 的输出固化进磁带
PYTHONPATH=backend/src python - <<'PY'
from pathlib import Path
from ktrack.services.llm import CassetteProvider, ExplanationContext, TemplateProvider
ctx = ExplanationContext(cause="unmastered", knowledge="三角函数的周期性",
                         mastery=0.21, item_id=1042, n_wrong=3)
CassetteProvider(Path("models/cassettes/explanations.jsonl")).record(ctx, TemplateProvider())
PY

# 回放：切到 cassette 后重启后端
echo "LLM_PROVIDER=cassette" >> .env
```

`cassettes/explanations.jsonl` 里预置了五种错因各一条，对应 `docs/10-用户手册.md`
的三个演示账号会触发的解析场景，所以 `make up` 之后按手册操作可以纯离线复现截图里的文字。
