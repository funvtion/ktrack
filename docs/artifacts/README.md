# `docs/artifacts/` 证据目录

本目录存放课程设计的**全部证据文件**：测试与覆盖率输出、静态检查结果、性能剖析与压测报告、模型评测数据、CI 与 TAPD 截图、界面与复现演练截图。

约定：

1. **只放证据，不放正文**。文档正文（01–11）引用这里的相对路径，例如 `docs/artifacts/coverage-index.md`。
2. **必须由命令真实产出**。每个文件的"生成方式"列写可复制的命令；手工填写的数字不算证据。
3. **文件名固定**。下表是团队各周应投放的内容，改名会导致引用文档失效；新增证据须同时更新本表与引用它的文档章节。
4. **一次执行一次归档**。同一文件被覆盖时，在文件内保留轮次与日期表头，便于趋势对比（如 pylint 评分趋势）。
5. 截图不含真实姓名/学号/手机号；演示数据一律来自种子脚本（见 09 号第 6 章）。
6. 状态列取值：`待产` / `已入库` / `缺失说明`（缺失须写明原因，对应 08 号第 10 章偏差）。

## 必需证据清单

### 测试与静态检查（07 / 08 号引用）

| 文件名 | 内容 | 生成方式（命令） | 主责 | 应入库周次 | 状态 |
| --- | --- | --- | --- | --- | --- |
| `pytest-最终结果.md` | 最终轮全量执行结果（用例数、通过/失败/跳过） | `pytest -q` 输出整理 | 测试 | W5–W6 | 待产 |
| `coverage-index.md` | 总体与分路径覆盖率，含 `ktrack/engine/` 各文件 | `pytest --cov=ktrack --cov-report=...` | 测试 | W4 起每周 | 待产 |
| `pytest-属性测试结果.md` | 05 号第 9 章五条不变量的 hypothesis 结果 | `pytest -m property -q` | 算法 | W4 | 待产 |
| `静态检查记录.md` | ruff / mypy / black 最终结果与遗留告警清单 | `ruff check` / `mypy` / `black --check` / `pre-commit run --all-files` | 后端A | W3 起每周 | 待产 |
| `pylint-评分趋势.md` | W1→W6 pylint 评分与关键修复动作 | `pylint ktrack` 按周记录 | 后端A | 每周 | 待产 |
| `api-用例统计.md` | API 测试条数（须 ≥60）与接口覆盖对照 | `pytest -m api --collect-only -q` | 测试 | W5 | 待产 |

### 性能与剖析（06 号引用）

| 文件名 | 内容 | 生成方式 | 主责 | 应入库周次 | 状态 |
| --- | --- | --- | --- | --- | --- |
| `jmeter-场景1-报告.md` | 并发作答提交：P50/P95/P99、RPS、错误率 | JMeter 命令行 + 聚合报告导出 | 后端A | W5 | 待产 |
| `jmeter-场景2-报告.md` | 学情报表查询 | 同上 | 后端A | W5 | 待产 |
| `jmeter-场景3-报告.md` | 错题推荐（含 cassette 回放） | 同上 | 后端A | W5 | 待产 |
| `jmeter-场景1.jmx` / `-场景2.jmx` / `-场景3.jmx` | 压测脚本本体（供他人重跑） | JMeter 保存 | 测试 | W5 | 待产 |
| `cprofile-基线.txt` | 优化前热点基线 | `python -m cProfile -s tottime ...` | 算法 | W4 | 待产 |
| `flamegraph-replay-before.svg` | 优化前火焰图 | `py-spy record -o ...svg` | 后端A | W5 | 待产 |
| `flamegraph-replay-after.svg` | 优化后火焰图 | 同上（同一场景、同一数据规模） | 后端A | W6 | 待产 |
| `lineprofiler-engine.md` | `ktrack/engine/` 行级耗时 | `kernprof -l -v` 输出整理 | 算法 | W5 | 待产 |
| `explain-查询计划.md` | 关键查询 `EXPLAIN (ANALYZE, BUFFERS)` 前后对比 | `psql` 内执行 | 后端A | W5 | 待产 |

### 算法评测（05 号引用）

| 文件名 | 内容 | 生成方式 | 主责 | 应入库周次 | 状态 |
| --- | --- | --- | --- | --- | --- |
| `eval-bkt-vs-baseline.csv` | BKT vs 滑动窗口基线 vs 全局先验的 AUC/RMSE/log-loss | `make eval` | 算法 | W4 起每次改动 | 待产 |
| `eval-参数敏感性.md` | 五参数扫描与两项消融结果 | `make eval`（带参数覆盖） | 算法 | W5 | 待产 |
| `dataset-数据说明.md` | 数据源、切分方式、随机种子与文件 sha256 | 生成脚本输出 | 算法 | W3 | 待产 |

### 项目管理与 CI（01 / 07 / 11 号引用）

| 文件名 | 内容 | 生成方式 | 主责 | 应入库周次 | 状态 |
| --- | --- | --- | --- | --- | --- |
| `tapd-需求池.png` | 需求条目全貌（编号与 02 号一致） | TAPD 导出/截图 | 组长 | W1 | 待产 |
| `tapd-燃尽图-W1.png` … `tapd-燃尽图-W6.png` | 六周燃尽，用于与 11 号第 6 章看板互证 | TAPD 截图，每周五 | 组长 | 每周 | 待产 |
| `tapd-缺陷列表.png` | 缺陷按等级与模块分布 | TAPD 导出 | 测试 | W6 | 待产 |
| `ci-构建历史.md` | cnb.cool 流水线各次构建编号与结果 | CI 页面整理 | 后端A | 每周 | 待产 |
| `ci-覆盖率门禁.png` | 覆盖率未达标时 CI 阻断的实证截图 | CI 截图 | 测试 | W5 | 待产 |
| `追溯-一致性检查.md` | 11 号矩阵自动校验结果（编号/路径/条数一致） | 校验脚本 | 组长 | W5–W6 | 待产 |
| `loc-统计.md` | 代码行数统计（目标 1.2–1.8 万，前后端分列） | 统计脚本 | 组长 | W6 | 待产 |

### 部署与复现（09 号引用）

| 文件名 | 内容 | 生成方式 | 主责 | 应入库周次 | 状态 |
| --- | --- | --- | --- | --- | --- |
| `compose-ps.txt` | `docker compose ps` 四服务 running/healthy | 命令输出重定向 | 后端A | W2 起 | 待产 |
| `offline-images.sha256` | `deploy/images/` 四个基础镜像 tar 的校验和 | `sha256sum` | 后端A | W2 | 待产 |
| `repro-路线A-记录.md` | 联网路线逐步执行结果与每步验证点 | 演练时填写 | 测试（非作者） | W5 | 待产 |
| `repro-路线B-记录.md` | 离线路线（`make offline-up`）演练结果 | 同上 | 测试（非作者） | W5–W6 | 待产 |
| `repro-镜像加速配置.png` | Docker Engine 镜像加速与 Resources→Proxies 清除手工代理的设置截图（DNS 污染处置证据） | Docker Desktop 截图 | 后端A | W2 | 待产 |

### 界面与演示（10 号引用）

| 文件名 | 内容 | 主责 | 应入库周次 | 状态 |
| --- | --- | --- | --- | --- |
| `ui-学生-<功能>-<序号>.png` | 学生端各页（练习、错题本、推荐、学情） | 前端 | W5–W6 | 待产 |
| `ui-教师-<功能>-<序号>.png` | 教师端各页（题库、组卷、知识点图谱、班级学情） | 前端 | W5–W6 | 待产 |
| `ui-管理-<功能>-<序号>.png` | 管理端各页（用户与角色、参数、日志与健康） | 前端 | W6 | 待产 |

## 按周投放节奏

| 周次 | 必须新入库的证据（最少集合） |
| --- | --- |
| W1 | `tapd-需求池.png`、`ci-构建历史.md` |
| W2 | `compose-ps.txt`、`offline-images.sha256`、`repro-镜像加速配置.png`、`tapd-燃尽图-W1.png`、`pylint-评分趋势.md` |
| W3 | `dataset-数据说明.md`、`静态检查记录.md`、`tapd-燃尽图-W2.png` |
| W4 | `cprofile-基线.txt`、`eval-bkt-vs-baseline.csv`、`pytest-属性测试结果.md`、`coverage-index.md` |
| W5 | 三份 `jmeter-场景*-报告.md` 与对应 `.jmx`、`flamegraph-replay-before.svg`、`lineprofiler-engine.md`、`explain-查询计划.md`、`api-用例统计.md`、`ci-覆盖率门禁.png`、`repro-路线A-记录.md`、`eval-参数敏感性.md` |
| W6 | `flamegraph-replay-after.svg`、`pytest-最终结果.md`、`tapd-缺陷列表.png`、`loc-统计.md`、`追溯-一致性检查.md`、`repro-路线B-记录.md`、全部 `ui-*.png` |

> 定稿判据：01–11 号文档中引用到的每一个 `docs/artifacts/` 路径都必须真实存在且状态为 `已入库`；缺失项在 08 号第 10 章与 11 号第 9.3 节自查清单中逐项说明。
