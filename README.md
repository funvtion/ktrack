# KTrack · 基于知识追踪的自适应学习与错题诊断平台

山东大学 软件工程 课程设计。后端 **FastAPI + PostgreSQL + Redis**，前端 **Vue 3 + Vite**，
AI 内核是 **BKT（贝叶斯知识追踪）**——一个有闭式更新式的概率模型，不需要训练、不需要 GPU、
不需要外网。错题解析默认走本地模板，教师和学生可另行启用 DeepSeek 学习助手。

仓库：<https://cnb.cool/sdu-ktrack/ktrack>

Windows 本机演示可先阅读 [启动诊断与扩展演示数据手册](docs/demo-runbook-20261124.md)：
包含一键启动/停止、旧容器端口冲突处理，以及可选的 10 知识点、50 题、15 名虚构学生初始化。
管理员真实功能见 [基础管理包说明](docs/admin-basic-management-20261124.md)。

### 课表和学习助手

升级数据库后，使用真实后端模式登录（开发环境可从 `/login?mock=0` 打开）。
管理员在「课表管理」创建行政班、关联同学期的课程班并维护学生名单，再点击表格节次排课。
教师可查看自己的授课节次和任教班级的周课表，学生可查看自己行政班的周课表。

如果已初始化六个演示课程班，可在仓库根目录运行下面的命令，为两个行政班填入示例课表。
脚本只写入本地 `ktrack_classroom_demo`，已排节次会保留。

```powershell
uv run --no-sync python -m alembic -c backend/alembic.ini upgrade head
$env:PYTHONPATH = 'backend/src'
uv run --no-sync python backend/scripts/seed_demo_timetable.py
```

在后端 `.env` 里设置 `DEEPSEEK_API_KEY` 和 `DEEPSEEK_MODEL`，再重启后端以启用学习助手。
开启正式试卷后，服务端会暂停该学生账号的 AI 功能。退出页面、刷新和断线会保留作答状态。
交卷后解除该试卷的限制。管理员或任教全部目标班的教师可在「发布管理 → 详情」结束作答，
结束后学生无法再提交该试卷，已提交成绩仍可查看。

## 5 分钟跑起来

前提：Python 3.11（**Windows 若开着 Smart App Control，必须用 python.org 官方签名版建 venv**，
否则 `_ssl.pyd` 被拦、测试会以 `LookupError: Backend 'asyncio' is not available` 的形式崩，
处置见 `docs/09` 的 F-10）、[uv](https://docs.astral.sh/uv/)、Docker Desktop。

下面每条命令都自带跨平台等价写法，**不依赖 make**（Windows 上 make 不是自带命令）。

```bash
git clone https://github.com/funvtion/ktrack.git && cd ktrack

# compose 的 api 服务声明了 env_file: .env，这个文件必须存在（内容全默认值，不含任何密钥）
copy .env.example .env        # Linux/macOS 用 cp

uv sync --extra dev                                   # 建 .venv 并装依赖（含 dev）
uv run --no-sync pre-commit install                   # 每个 clone 各装一次；Git 钩子不会随仓库传播
uv run --no-sync python backend/scripts/gen_data.py    # 合成数据，固定种子 → 逐位可复现
uv run --no-sync python -m pytest -q -m "not slow" --cov # 通过数以当前 SHA 为准；不选择 PostgreSQL slow 用例
docker compose up -d db cache                          # 只起 PostgreSQL + Redis
uv run --no-sync python -m alembic -c backend/alembic.ini upgrade head
uv run --no-sync python backend/scripts/seed_db.py      # 固定主键，重复执行行数不变
uv run --no-sync python backend/scripts/run_api.py     # 后端热重载，不装容器也能跑
```

浏览器打开 <http://127.0.0.1:8000/api/docs>，`POST /api/v1/analytics/replay` 试一把序列重放。
再开一个终端起前端：

```bash
cd frontend && npm ci && npm run dev        # http://127.0.0.1:5173，页面已接好"整班序列重放"
```

一条命令确认后端活着且不依赖数据库：

```bash
curl http://127.0.0.1:8000/healthz
# {"status":"ok","version":"0.1.0","environment":"development","llm_provider":"template"}
```

装了 make 的话，对应命令是 `make venv` / `make data` / `make cov` / `make infra` /
`make migrate` / `make seed` / `make dev-api`，
一条 `make ci` 跑完全部质量门禁。`docs/09-部署与复现手册.md` 是这套流程的完整版，含失败排查。

## 三条复现路线

同一份 `docker-compose.yml` 靠环境变量切换镜像来源，**不需要改文件**：

| 路线 | 适用场景 | 怎么做 |
| --- | --- | --- |
| A 官方镜像 | 能直连 Docker Hub 或已配好镜像加速 | `make infra` 即可 |
| B CNB 制品库（待 W2 验证） | 拉官方镜像慢/被 DNS 投毒 | `.env` 里设 `PG_IMAGE`/`REDIS_IMAGE`/`BACKEND_IMAGE`/`FRONTEND_IMAGE` |
| C 完全离线 | 答辩现场无网 | `make offline-load && make offline-up`，镜像 tar.gz 在 `deploy/images/`（sha256 校验后 `docker load`） |

路线 C 的 tar 包 **不进 Git**（约 235 MiB，仓库是公开的），只提交 `MANIFEST.txt` 与 `tarballs.sha256`，
tar 本体放 CNB 制品/Release 附件。

## 目录地图

```
backend/src/ktrack/engine/   算法层：bkt / mastery / recommend / dataset / evaluate
                             ↑ 这一层不许 import fastapi/sqlalchemy/redis/pydantic，
                               由 tests/test_engine_purity.py 用 AST 扫描强制
backend/src/ktrack/api/      路由与请求校验
backend/src/ktrack/services/ 认证、权限、题库/组卷、知识点子树与 LLM Provider
backend/src/ktrack/db/       主干 18 张 ORM 表、会话基座、幂等演示种子
backend/migrations/          Alembic 环境与版本化迁移
backend/scripts/             seed_db / gen_data / eval / bench_replay / profile_replay / load_images
frontend/                    Vue 3 三角色工作台（学生/教师/管理员）+ 本地 Mock 层
deploy/                      initdb SQL、离线镜像包
docs/                        11 份交付文档 + artifacts（评测表、敏感性表、性能图、剖析报告）
requirements/                70 条需求池，需求编号是 RTM 的主键
load-tests/                  JMeter 三个场景的计划与验收阈值
```

## 质量门禁

```bash
make ci     # ruff + black + mypy + pylint + pytest --cov
```

W1 于 2026-10-26 复测：ruff/black/mypy 全清，pylint 10.00/10，非慢速测试 120 passed、覆盖率 97.55%；
PostgreSQL 迁移与幂等种子慢测另有 1 passed。原始验证命令见 `docs/09` 的 4.2/4.6。

可复现的核心结论，一条命令重跑：

```bash
make eval     # BKT vs 滑动窗口基线：AUC / RMSE / LogLoss + 参数敏感性 + 学习曲线图
make bench    # 序列重放 朴素双层循环 vs 向量化：5.1x / 11.5x / 17.7x（200²/500²/1000²）
```

产出直接写进 `docs/artifacts/`，答辩 PPT 与 `docs/05`、`docs/06` 引用同一份文件，不手抄数字。

## 当前基线与历史冻结记录

2026-11-17 核对：主干 `master@06ed82a` 含已合并 PR #12 与 MR #14，迁移 head `20261103_0006`，18 张业务表（不含 `alembic_version`）。MR #15 的单条前驱写入在功能分支待评审和合并。

D 对 PR12 历史候选 `3e71852` 的验收详情见 [PR12 验收结论](docs/PR12验收结论与M2后续协作清单-20261115.md)；MR #15 的验收 SHA 和证据见 [算法协作说明](docs/算法模块进展与协作需求.md#d-验收索引mr-15)。删除保护、批量写入和 M2 CSV 仍待交付。

[2026-11-13 冻结记录](docs/基线冻结记录-20261113.md)继续保留 `41180dc`、17 张表、0005 的历史状态，不代表 PR12 候选的结构。

## 前端工作台（当前主干）

`frontend/` 已从"整班序列重放联调页"升级为学生 / 教师 / 管理员三套工作台：
Vue Router + Pinia 会话 + 统一 Axios 客户端 + 路由角色守卫，Element Plus 组件与
ECharts 图表均带加载 / 空 / 错误三态。

主干已具备 M1/M3 基础接口、授课关系、前驱表和子树组卷；完整 M2 API 以及 M4–M6 业务闭环仍未实现，前端默认启用明确标注的本地 Mock。
（`VITE_USE_MOCK=true`），路径与字段名严格对齐 `requirements/需求池.md`；
关闭 Mock 即走真实 `/api/v1`，页面代码不需要改。详见 `frontend/README.md`。

```powershell
cd frontend
npm install
npm run dev        # http://127.0.0.1:5173，顶栏显示"演示数据（本地 Mock）"
npm run build      # vue-tsc 严格类型检查 + 产物
npm run test:mock  # Mock 层 41 项业务断言
```

演示账号：`student_demo` / `teacher_demo` / `admin_demo`，口令 `KTrackDemo123!`；
学生加入班级的邀请码 `KT2026`。

## 演示数据说明

M1 已交付：`users` / `user_roles` 表与三条演示账号（`student_demo` / `teacher_demo` / `admin_demo`，
口令 `KTrackDemo123!`）可直接登录，注册、登录和会话撤销接口已上线；授课权限按班级—教师
多对多关联（`class_teachers`，迁移 `20261103_0005`）判定。`data/attempts.csv` 里的
**学生下标 0 / 1 / 2** 仍是所有截图的固定数据来源（快学型 / 慢热型 / 高遗忘型），
两套标识同时保留：登录用演示账号，截图与复算用 CSV 下标。

## 文档索引

`docs/README.md` 是总目录。评审顺序建议 01 → 02 → 03 → 04 → 05 → 07 → 08 → 06 → 09 → 10 → 11。

## 安全约束

**这是公开仓库。** `.env`、数据库 dump、镜像 tar、`node_modules`、JMeter 结果全部在
`.gitignore` 里，push 前由 `backend/scripts/guard_committed_files.py` 与 pre-commit 双重拦截。
CI 的 token 走 CNB 内置密钥，不写进 `.cnb/` 配置文件。
