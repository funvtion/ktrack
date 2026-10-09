# load-tests/

JMeter 三场景。`.jmx` 脚本入库，`.jtl` 原始结果与 HTML 报告目录**不入库**
（单场 500 并发 × 60 s 的 jtl 轻松上百 MB），报告结论与截图归档到 `docs/artifacts/`。

## 前置

- JDK 17 + JMeter 5.x，`JAVA_HOME` 已配（W0 内每人验证：`jmeter -v` 能出版本号）
- 后端已起：`make up`，确认 `curl http://127.0.0.1:8000/healthz` 返回 `{"status":"ok"}`
- 参数化数据：`make data` 生成 `data/attempts.csv`，脚本用 CSV Data Set Config 读取

## 三个场景（对应方案 6 节，不许只测首页）

| 脚本 | 目标 | 并发/时长 | 关注点 |
|---|---|---|---|
| `01-submit-peak.jmx` | `POST /api/v1/attempts` | 500 × 60 s | 判分 + BKT 更新 + 快照写入全链路 |
| `02-mastery-query.jmx` | `GET /api/v1/analytics/mastery` | 500 × 60 s | Redis 缓存开/关两轮，P95 对比 |
| `03-replay-cpu.jmx` | `POST /api/v1/analytics/replay` | 500 × 60 s | CPU 密集；配 py-spy 出火焰图 |

验收线：P95 < 500 ms、错误率 < 0.1%、TPS 记入 `docs/06`。
03 场景必须留下"发现瓶颈 → profile → 优化 → 复测"的闭环数据。

## 运行

```bash
jmeter -n -t load-tests/03-replay-cpu.jmx -l results/03.jtl -e -o report-03
```

先测 5 次预热再正式跑；结果表格截图命名 `jmeter-场景3-报告.png` 存进 `docs/artifacts/`。
