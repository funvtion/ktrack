# Windows 演示、初始化与运行手册

本工具包最初在 `8a01a00` 基线上开发。`feat/demo-toolkit-m4` 从 M4 主干 `8a54bd5` 独立接入，启动脚本和演示数据可单独使用。
使用 Docker 运行 PostgreSQL/Redis，本机运行 FastAPI/Vite；不依赖本机 make，也不依赖 GPU/真实 LLM。

## 首次准备

安装 Python 3.11、uv、Node.js（建议 20 或以上）、Git、Docker Desktop，并启动 Docker 引擎。
安装软件后重新打开 PowerShell，使 PATH 生效。代码已存在时不需要重新 clone。
以下命令均从仓库根目录执行；路径以自己的实际位置为准：

```powershell
cd 'E:\山东大学\大三\软件工程\课设\ktrack'
git status --short
# 仅在工作区干净且需要同步主干时，切回 master 后执行 git pull --ff-only origin master。
```

开发中不要为了同步而覆盖本地修改；此工具不执行 git pull/reset/切分支。

## 先诊断，再启动

```powershell
# 默认仅诊断，不创建环境文件、不写数据库、不启动/停止服务。
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\dev.ps1

# 首次使用空库：建表并初始化完整演示数据，再启动前后端。
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\dev.ps1 -Mode Start -InitializeDemo

# 日常使用已有数据库：不升级迁移、不写种子。
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\dev.ps1 -Mode Start
```

ExecutionPolicy Bypass 仅作用于此进程，不修改系统永久策略。脚本兼容 Windows PowerShell 5.1 和 PowerShell 7；内部提示使用英文，避免旧版 PowerShell 的中文脚本编码问题。
首次缺少 `.venv`/前端依赖时会分别执行 `uv sync --locked --extra dev`、`npm ci`；更新代码后需要重新同步依赖，可加 `-InstallDependencies`。
`.env` 不存在时仅从 `.env.example` 创建；已有 `.env` 不覆盖，不打印口令或完整连接串。

Start 模式只启动 `db cache` 容器。若 Docker Hub 无法拉取，可按既有离线镜像装载说明运行 `backend/scripts/load_images.py`，不要修改为未经验证的镜像地址。
默认 URL：

- 前端：`http://127.0.0.1:5173/login?mock=0`；
- 健康检查：`http://127.0.0.1:8000/healthz`；
- 接口文档：`http://127.0.0.1:8000/api/docs`；
- OpenAPI：`http://127.0.0.1:8000/api/openapi.json`。

`/api/docs` 是调试页面，`/api/openapi.json` 才是可导入 Apifox 的数据。此工具不自动更新 Apifox。

## 旧容器和端口冲突

如果浏览器显示旧的“知识追踪引擎联调”页，检查 `docker compose ps` 中的旧 `web/api` 是否仍运行。
需要切换到本机开发模式时，显式执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\dev.ps1 -Mode Start -StopLegacyContainers
```

此开关只停止本 Compose 项目的 `web/api`，保留 db/cache 和数据卷。普通 Start 不擅自停止它们。
端口被其他程序占用时，脚本显示端口与 PID 并退出，不结束未知进程，也不悄悄跳到其他端口。
需要同时开第二套本机前后端，可选择成对端口：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\dev.ps1 -Mode Start -ApiPort 8001 -WebPort 5174
```

工具启动的 Vite 通过 `VITE_DEV_API_TARGET` 代理到选定 API 端口，并关闭 Mock。默认代理仍为 8000，原手工启动方式不变。
若同项目进程已在端口监听，则检查 HTTP 就绪后复用；手工启动的 Vite 请自行确认 Mock 与代理设置，脚本不会篡改现有进程的环境变量。

## 日志和停止

前后端在隐藏进程中启动，不弹出额外控制台。日志位于 `.dev-run/`，不提交 Git。

```powershell
Get-Content .dev-run\Api-8000-5173.err.log -Tail 40
Get-Content .dev-run\Web-8000-5173.out.log -Tail 40

powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\dev.ps1 -Mode Stop
# 第二套端口需要传入对应端口。
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\dev.ps1 -Mode Stop -ApiPort 8001 -WebPort 5174
```

Stop 只结束状态文件记录、创建时间和命令行均匹配的本工具进程树。手工启动/复用的服务不停止；db/cache 不停止。
若启动中途失败，先检查日志，再按相同端口执行 Stop 清理本工具已启动的进程。
不要用 `docker compose down -v` 清理普通启动故障，否则会删除持久化数据。

## 扩展演示数据

完整样本包含：

- “初中数学演示课”10 个知识点、50 道已发布题，每个知识点 5 题，难度 1～5 各一题；
- 单选 10、多选 10、判断 10、填空 20；
- 15 名使用虚构姓名的学生，首次创建均加入“演示 1 班”；另有教师/管理员各一个。

固定记录 ID 与此前本机扩充数据一致。原 `seed_db.py` 和 `seed_database` 不变，成员原有小种子和测试预期不受影响。

```powershell
# 默认只读预览；原基础种子必须存在。
uv run --no-sync python backend/scripts/seed_demo_extended.py

# 只补缺少的固定演示样本。
uv run --no-sync python backend/scripts/seed_demo_extended.py --apply

# 空库已升级迁移后，初始化基础种子并扩充。
uv run --no-sync python backend/scripts/seed_demo_extended.py --bootstrap --apply
```

`--bootstrap` 只在用户/课程均空时调用原种子；已有演示课程时跳过，避免把已修改的演示角色重新授回。非空库缺少固定演示课程时拒绝自动初始化。
空库的基础种子与扩充是两个事务；基础种子成功后扩充失败，可修复后重跑。扩充中的所有新增记录则在同一事务内提交/回滚。
默认预览不修改姓名、行数或角色，也不先写原种子。编码/ID 冲突会拒绝覆盖。
重复执行保留已编辑的题目/节点、改名、密码、角色、停用、退班和软删，不恢复这些业务状态；仅将原默认姓名“演示学生”一次性改为“陈子涵”。
其他课程、自建知识点、题目和账号不删除；“10/50/15”是固定演示样本目标，不是强制把全库清理到这些总数。
脚本只允许 development/test 环境以及本机/Compose 内的 ktrack 或独立 *_test 库。

## 演示账号

### 六班教学演示

六班脚本在本地 PostgreSQL 的 `ktrack_classroom_demo` 里生成三门课程。数学1班和数学2班共用教师，物理2班有主讲和协同教师。两组各 15 名虚构学生分别修读三门课。

首次从仓库根目录运行下面的命令。启动 Docker Desktop 后创建专用数据库，再让脚本迁移并生成数据。目标数据库已经创建时，从预览命令继续。

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uv sync --locked --extra dev
docker compose up -d --wait db cache
docker compose exec -T db createdb -U ktrack ktrack_classroom_demo

# 预览目标库及场景规模
uv run --no-sync python backend/scripts/seed_classroom_demo.py
# 执行迁移并生成六班样本
uv run --no-sync python backend/scripts/seed_classroom_demo.py --apply --bootstrap
```

脚本从 `.env` 或当前进程环境读取数据库连接，使用同一 PostgreSQL 实例内的 `ktrack_classroom_demo`。如果自定义了 Docker 的 PostgreSQL 用户，创建数据库时使用相应用户名。脚本执行中断后，可用同一条命令继续生成。再次执行会复用对应的班级、正式提交和归档。

在本机启动六班演示前，备份 `.env`，将其中 `DATABASE_URL` 的数据库名换成 `ktrack_classroom_demo`，再运行本手册的 Start 命令。已运行的前后端可以用脚本的 Stop 和 Start 重启以加载配置。

| 可用账号 | 授课或学习范围 |
| --- | --- |
| `teacher_demo` | 数学1班和2班 |
| `teacher_bio_demo` | 生物1班和2班 |
| `teacher_physics_demo` | 物理1班和2班 |
| `teacher_physics_partner` | 物理2班 |
| `student_demo` | 三科1班 |
| `classroom_student_01` 至 `classroom_student_15` | 三科2班 |

所有新增账号沿用下方的演示口令。空库生成后可查看 9 份发布试卷、3 份待发布草稿、180 份正式作答、错题与订正，以及数学1班的 CSV 学情归档。试卷标题带「[模拟]」标记。

全部为虚构演示信息，共用公开本地演示口令 `KTrackDemo123!`。它不会重置已修改过的密码。

| 账号 | 姓名/角色 |
| --- | --- |
| student_demo | 陈子涵 |
| student_demo02 | 林思远 |
| student_demo03 | 许一诺 |
| student_demo04 | 周沐辰 |
| student_demo05 | 沈星禾 |
| student_demo06 | 顾语桐 |
| student_demo07 | 江亦然 |
| student_demo08 | 苏明轩 |
| student_demo09 | 程予安 |
| student_demo10 | 陆书瑶 |
| student_demo11 | 宋嘉宁 |
| student_demo12 | 叶景行 |
| student_demo13 | 唐若溪 |
| student_demo14 | 方逸舟 |
| student_demo15 | 魏清和 |
| teacher_demo | 演示教师 |
| admin_demo | 演示管理员 |

当前数据库在 Docker `ktrack-db-1`，默认本机 127.0.0.1:5432、库名 ktrack，持久化卷 ktrack_pgdata。其他电脑拉取代码后必须运行初始化命令才能生成相同数据，不会从 CNB 自动下载你的本机数据库。

## 管理员演示流程

部署包含管理员基础管理包时，可以演示以下功能。工具包单独部署时，可从 `/courses` 查看演示课程与题库，核对 10 个知识点和 50 道题。

1. 关闭 Mock，以 admin_demo 登录 `/admin/stats`，检查真实基础计数；用户总数应为初始 17，学生 15。人工新增数据后以实际统计为准。
2. `/admin/users` 按学生筛选，检查第一页 10 人、第二页 5 人，再搜索“林思远”。
3. 如需演示角色变更，先单独注册临时演示账号，再替换该账号角色；不要用唯一管理员演示降权。
4. `/admin/audit` 用 `user.role.update` 和操作者/日期筛选，查看旧→新角色摘要。
5. 查看 `/courses` 中的演示课程及题库，核对 10 知识点和 50 题。

日志缺少历史角色或结果字段时显示“未记录”。管理员基础管理包的仓库说明位于 `docs/admin-basic-management-20261124.md`。
