# KTrack 前端（三角色工作台）

> 对应《团队成员任务分工与执行指南》第 7 节「成员C：前端的工作」。
> 目标是把需求池里已定义的 REST 契约做成学生、教师、管理员真正能用的三套工作台，
> 而不是一个只能演示接口的文本框。

## 1. 现在能做什么

| 角色 | 页面 | 覆盖需求 | 后端状态（2026-11-22） |
| --- | --- | --- | --- |
| 通用 | 登录、注册、个人资料、403、404 | `REQ-M1-001/002/007`、`REQ-X-001` | **真实** |
| 通用 | 序列重放 `/replay`（公开页，无需登录） | `REQ-M4-005` 的联调工具，对应 `POST /analytics/replay` | **真实**（engine 重放） |
| 学生 | 课程列表、课程详情（知识点树） | `REQ-M2-004/008` | **真实**（MR #19）；`mastery` 本轮恒为 null |
| 学生 | 在线作答、判分结果、作答历史 | `REQ-M4-001~007` | Mock；真实作答接口未交付 |
| 学生 | 错题本、推荐练习、我的学情 | `REQ-M4-005`、`REQ-M5-001~008`、`REQ-M6-002` | Mock；真实接口未交付 |
| 教师 | 班级与邀请码 | `REQ-M1-005/008` | **真实** |
| 教师 | 课程与知识点维护（树 / 前驱 / 环检测提示） | `REQ-M2-001~008` | **真实**（MR #19 课程/知识点/前驱）；M2 CSV 未交付 |
| 教师 | 题库管理（四种题型 / 筛选 / 分页）、题目编辑器（管理员） | `REQ-M3-001~008` | 题库读取与管理员直写**真实**；教师直写旧接口 403，需走申请 |
| 教师 | 题目申请、管理员审核、题目版本 | `REQ-M3-001~008` | **页面已提交，A 第②批已交付，待完整配对验收** |
| 教师 | 旧单知识点组卷、保存草稿试卷 | `REQ-M3-001~008` | 生成/存草稿**真实**；旧 `/tests` 仅历史兼容 |
| 教师 | 多知识点组卷草稿、差异刷新、多班固定发布、已发布列表/详情 | `REQ-M3-004~008` | **页面已提交，A 第③批已交付，待完整配对验收** |
| 学生 | 正式作答/结果/正式历史 | `REQ-M4-001~007` | **页面已提交，B 正式路由已交付，待完整配对验收** |
| 教师/管理员 | 课程 BKT 参数、学生重放、管理员重建 | `REQ-M4-008/009` | **页面已提交，B 正式路由已交付，待完整配对验收** |
| 教师 | 班级学情（矩阵 / 排名 / 曲线 / CSV） | `REQ-M6-001/002/003/005` | Mock；真实接口未交付 |
| 管理员 | 数据看板、用户与角色、系统参数、审计日志 | `REQ-M1-004`、`REQ-M4-008/009`、`REQ-M6-004/006/007` | 页面为 Mock；仅角色变更 API 存在，列表/参数/审计接口未交付 |

> **页面存在、API 客户端存在，不等于真实后端已交付。** 关闭 Mock 后只有上表标“真实”的能力可用；其余页面会显示空态、403/404 或“未接入”，不能作为真实业务链路验收。

未做（属于 Could 或后端未冻结）：

- 知识点图谱力导向图（`REQ-M2-009`，Could；当前是树形列表降级版）
- 班级热力图（`REQ-M6-008`，Could；当前是着色表格，可读性优先）
- LaTeX 公式渲染（`REQ-M3-009`，Could）
- 修改口令（后端接口未冻结，页面不给假入口）
- 单题作答（推荐题原地开练需要新的契约，见第 7 节）

## 2. 运行

```powershell
cd frontend
npm install            # 或 npm ci（lock 与 package.json 同步后）
npm run dev            # http://127.0.0.1:5173
npm run build          # vue-tsc --noEmit && vite build
npm run lint           # eslint src
```

开发期 `vite.config.ts` 把 `/api` 代理到 `http://127.0.0.1:8000`，所以只要后端起来了，
切到真实接口不需要改任何页面代码。

## 3. Mock 层：为什么有、怎么关

**现状**：`backend/src/ktrack/api/v1.py` 已挂载认证、班级、课程/知识点（MR #19）、题库、组卷生成与保存、授课关系和整班重放等基础路由；
M4–M6 的作答、错题、推荐、学情、管理员看板/参数/审计等完整业务接口仍未交付。按分工指南 7.2：

> API 未冻结时，可以使用明确标注的本地 mock，但接口一旦由决策者确认，
> 必须删除重复 mock 并以真实 API 为准。

因此：

- Mock 数据在 `src/api/mock/`，路由表按需求池与**真实契约**实现，不是随手编的假结构；
- 页面里不出现 `if (mock)` 分支，只有 `src/api/http.ts` 一处挂载 adapter；
- 顶栏常驻 `演示数据（本地 Mock）` 标签，登录页标注演示口令，避免把演示数据当真实数据；
- 关闭方式：访问 `?mock=0` 立即切真实 API，或设 `VITE_USE_MOCK=false`；`?mock=1` 可强制开启。
- 默认值按环境区分（dev 开、build 关），所以即使 `.env.production` 被 `.gitignore` 忽略，
  镜像构建出来也不会误用演示数据——这一条是 W0 复核时补的，见第 10 节。

**关闭 Mock 后的真实范围**：仅第 1 节标“真实”的能力可用；作答/判分/历史、错题/推荐/学情、班级学情、管理员看板/参数/审计会显示空态或错误，不能宣称“关闭 Mock 后所有页面直接可用”。

Mock 内部实现了判分、BKT 更新、错题生成、幂等键去重、组卷无解、前驱成环、CSV 导入行级报错等交互逻辑，用于界面演示；
这些是**浏览器内存演示数据**，不代表真实后端持久化，也不能作为 PostgreSQL/整链路的验收证据。

**删除 Mock 的步骤**（接口冻结后）：

1. `.env.development` 改 `VITE_USE_MOCK=false`；
2. 删除 `src/api/mock/` 与 `src/api/http.ts` 里的 adapter 挂载；
3. 用后端 OpenAPI 校对 `src/api/types.ts` 的字段名，改动只发生在这一个文件；
4. 跑 `npm run build`，页面不需要动。

## 4. 接口契约映射

所有请求都从 `src/api/` 的模块发出，页面不直接 import axios。路径与需求池一一对应：

| 模块 | 前端方法 | 接口 | 真实后端状态 |
| --- | --- | --- | --- |
| 认证 | `authApi.login/register/me/logout` | `POST /auth/login`、`/auth/register`、`/auth/logout`、`GET /users/me` | **真实** |
| 用户 | `adminApi.users/setRole` | `GET /users`、`PUT /users/{id}/role` | 列表 Mock；角色变更 API 真实、页面未接真实列表 |
| 班级 | `classApi.*` | `GET/POST /classes`、`POST /classes/join`、`GET/DELETE /classes/{id}/members`、`/classes/{id}/invite-codes`、`DELETE /invite-codes/{code}` | **真实**（M1） |
| 课程 | `courseApi.list/detail/create/update/remove` | `GET/POST /courses`、`GET/PUT/DELETE /courses/{id}`（`page_size`、`semester`、`q`） | **真实**（MR #19） |
| 知识点 | `courseApi.tree/search/prerequisites/createPoint/updatePoint/deletePoint/addPrerequisite` | `GET /courses/{id}/knowledge-points`、`GET /knowledge-points/search`、`GET /knowledge-points/{id}/prerequisites`、`POST /knowledge-points`、`PUT/DELETE /knowledge-points/{id}`、`POST /courses/{course_id}/knowledge-points/{knowledge_point_id}/prerequisites` | **真实**（MR #19；前驱写入限授课教师/管理员） |
| 题库 | `questionApi.*` | `GET/POST /questions`、`GET/PUT/DELETE /questions/{id}`、`GET /questions/stats`、`POST /questions/import` | **基础接口真实**；修改申请/审核/不可变版本未交付 |
| 组卷 | `questionApi.generate/savePaper/papers/paper/publish` | `POST /tests/generate`、`POST /tests`、`GET /tests`、`GET /tests/{id}`、`POST /tests/{id}/publish` | 生成/存草稿真实；列表/详情/发布 Mock 或未接入 |
| 作答 | `attemptApi.submit/result/history` | `POST /attempts`、`GET /attempts/{id}`、`GET /students/{id}/attempts` | Mock；真实接口未交付 |
| 知识追踪 | `attemptApi.replay/config/updateConfig/rebuild/series` | `POST /analytics/replay`、`GET/PUT /knowledge-tracing/config`、`POST /knowledge-tracing/rebuild`、`GET /knowledge-tracing/replay` | 重放真实；config/rebuild/series Mock |
| 错题 | `learningApi.wrongQuestions/setCause/retry/errorStats/recommendNext` | `GET /wrong-questions`、`PUT /wrong-questions/{id}/cause`、`POST /wrong-questions/{id}/retry`、`GET /students/{id}/error-stats`、`GET /students/{id}/recommend-next` | Mock；真实接口未交付 |
| 推荐 | `learningApi.recommend` | `GET /recommend?limit=` | Mock；真实接口未交付 |
| 学情 | `learningApi.masteryTable/learningCurve/gradeSummary` | `GET /classes/{id}/mastery-table`、`GET /students/{id}/learning-curve`、`GET /classes/{id}/grade-summary` | Mock；真实接口未交付 |
| 管理 | `adminApi.stats/auditLogs/params/updateParams/exportCsv/importCsv` | `GET /admin/stats`、`GET /admin/audit-logs`、`GET/PUT /admin/params`、`GET /export/{scope}.csv`、`POST /import` | Mock；真实接口未交付 |
| 题目申请/审核 | `questionRequestApi.list/detail/create/approve/reject/withdraw/versions` | `GET/POST /question-requests`、`/question-requests/{id}`、`approve`、`reject`、`withdraw`、`GET /questions/{id}/versions` | 页面已提交，A 第②批已交付，待完整配对 |
| 组卷草稿/发布 | `testDraftApi.*`、`publicationApi.*` | `POST /test-drafts/preview`、`/test-drafts`、`/test-drafts/{id}`、`diff`、`sync`、`POST /publications`、`GET /publications`、`GET /publications/{id}` | 页面已提交，A 第③批已交付，待完整配对 |
| 正式作答 | `studentPublicationApi.*`、`officialAttemptApi.*` | `GET /student/publications`、`/student/publications/{id}`、`POST /attempts`、`GET /attempts/{id}`、`GET /students/{id}/attempts` | 页面已提交，B 正式路由已交付，待完整配对 |
| 追踪 | `tracingApi.config/updateConfig/replay/rebuild` | `GET/PUT /courses/{id}/knowledge-tracing/config`、`/knowledge-tracing/replay`、`/knowledge-tracing/rebuild` | 页面已提交，B 正式路由已交付，待完整配对 |

> **接口客户端存在不等于后端已交付**：上表“真实”是本轮可关闭 Mock 验证的范围；M4 页面已提交，A 第②/③批与 B 正式路由已交付但尚未合并为同一主干，不能把未完整配对状态写成整包可用。Mock/未接入页面仅作界面演示。旧 `/tests` 页面只保留历史兼容，新流程走 `/test-drafts` 与 `/publications`。

> 例外说明：`GET /questions/{id}` 不在需求池的逐条列表里，但"编辑题目"必须有单条读取；
> 已按 M3 的 CRUD 语义补在契约中，合并前需决策者确认。

## 5. 目录结构

```text
src/
├── api/                类型契约、HTTP 客户端、按模块拆分的 API 方法、Mock 层
│   ├── types.ts        唯一字段来源（snake_case，与后端 ORM/接口一致）
│   ├── http.ts         令牌注入、401 静默续期、403 透传、Mock 挂载
│   └── mock/           db（演示数据）、handlers（内存 REST）、adapter（axios）
├── components/         AsyncState、EChart、MasteryTag、CauseTag、StatCard、PageHeader…
├── layouts/AppShell.vue 三角色侧边栏 + 顶栏（Mock 标签 / 角色 / 退出）
├── router/index.ts     路由表 + 角色守卫 + 401 跳转
├── stores/session.ts   Pinia 会话、令牌、角色、首页路径
├── utils/              格式化、掌握度分档、BKT 前端只读镜像
├── views/
│   ├── auth/           登录、注册
│   ├── common/         课程列表、课程详情
│   ├── student/        作答、结果、历史、错题本、推荐、学情
│   ├── teacher/        班级、知识点维护、题库、题目编辑、组卷、班级学情
│   ├── admin/          看板、用户角色、参数、审计
│   └── error/          403、404
└── styles/index.css    设计变量与 Element Plus 覆写
```

## 6. 界面约定（对应分工指南 7.6）

- **组件**：优先 Element Plus，不自造基础控件；图标用 `@element-plus/icons-vue`。
- **图表**：每张 ECharts 都有标题、图例（多系列时）、单位（%）与空数据态；
  数据来自 `EChart` 组件的 `empty` 属性，不画一张空白画布。
- **表格**：加载 / 空 / 错误三态由 `AsyncState` 统一包裹；分页在后端筛选参数变化时重置到第 1 页。
- **表单**：错误定位到具体字段（`el-form-item prop` + `rules`），业务校验（选项与答案一致性）
  在提交前再校验一次，并明确提示是哪条规则。
- **权限**：未登录跳登录页并带 `redirect`；已登录无权限跳 `/403`；
  403 页面写明"前端守卫与后端 RBAC 都必须拒绝"。
- **不硬编码**：不在浏览器里写答案、管理员入口或敏感字段；演示口令是公开的种子数据
  （`KTrackDemo123!`），页面已标注"演示账号"。
- **桌面优先**：1440 宽度下三栏；`900px` 以下侧边栏收成图标栏，表格横向滚动。

## 7. 已知限制与待决策

**真实后端范围（2026-11-22）**：本轮只有认证/班级、课程、知识点、前驱、题库基础、组卷生成与存草稿、整班重放可关闭 Mock 使用；
作答/判分/历史、错题/推荐/学情、班级学情、管理员看板/参数/审计等真实接口尚未交付，页面保留为 Mock 演示，不得宣称“关闭 Mock 后整套系统可用”。
组卷仍是单知识点子树 + 难度配额，多知识点分组配额、固定发布版本未实现；题目编辑直接更新原题，无独立审核草稿或不可变版本。

**M4 页面（2026-11-24）**：已提交题目申请/审核、多知识点草稿与差异/多班发布、学生正式作答/结果/历史、追踪参数/重放/重建页面；A 第②/③批与 B 正式路由已交付，但尚未合并为同一主干，页面必须按固定 A/B/C 配对 SHA 做完整验收，不能把未配对状态写成整包可用。旧 `/tests` 页面只保留历史兼容，新流程不得混用旧接口。

1. **单题作答**：推荐接口返回单题（`REQ-M5-003`），但作答契约以试卷为单位（`REQ-M4-001`），
   所以推荐卡片的按钮跳到该课程已发布试卷，而不是原地开练。等决策者确认单题作答契约后，
   只需在 `PracticeView` 增加一个按 `question_id` 取题的入口；该链路当前仅在 Mock 演示模式可用。
2. **判分明细**：`GET /attempts/{id}` 只对本次会话提交的记录可用；种子里的历史作答
   只能展示总分与正确率（历史页已按此设计）。若需要历史明细，需要后端补 `attempt_items` 查询。
3. **修改口令**：M1 只冻结了登录/刷新/登出，没有修改口令接口；个人资料页用提示代替假按钮。
4. **热力图**：`REQ-M6-008` 是 Could，当前矩阵用颜色辅助 + 数值文本，先保证可读。
5. **角色切换**：管理员调整角色后，被调整用户需要重新请求（刷新页面）才会看到新菜单；
   前端没有做 WebSocket 推送，这是预期行为。

## 8. 质量门禁

```powershell
npm run lint      # eslint（vue3-essential + @typescript-eslint/recommended）
npm run build     # vue-tsc --noEmit 严格类型检查 + vite 产物
npm run test:mock # Mock 层 + 序列解析 + 重放数值冒烟：68 项断言
```

`tsconfig.json` 开启 `strict`、`noUnusedLocals`、`noUnusedParameters`，
所以未使用的导入、隐式 any 都会让构建失败——这是刻意的，避免"能跑就行"。

`test:mock` 用 esbuild 把 `scripts/smoke-mock.ts` 打包后直接调用内存路由表，覆盖：

- 登录成功 / 错误口令 401 / 无令牌 401；
- **课程与知识点**：课程列表分页/`q`/角色可见范围、详情统计口径、树 `{course_id,nodes}` 与 `mastery=null`、搜索 `course_id` 必填与 `limit`、直接前驱 `{id,code,name}`、节点增改删、`kp_code_exists`/`invalid_parent`/`tree_cycle`、课程与知识点删除保护 409；
- 题库筛选（本课程 17 题）；
- 组卷无解返回 409 并说明缺口、正常组卷题量与总分；
- 提交作答判分（1 对 1 错得 10 分）、掌握度变化、错题自动生成；
- 同一幂等键回放首次结果（不重复计分）；
- 推荐理由与 `template` Provider；班级矩阵 6×8；
- 学生访问管理员接口 403、管理员看板、CSV 导出 BOM、重复加入班级 409；
- **M2 前驱写入**：课程级新路径 201、重复边 409 `duplicate_relation`、自环/间接成环 422 `prerequisite_cycle` 且 `cycle_path` 首尾闭合、跨课 422 `cross_course`、缺节点 404 `missing_node`、未登录 401 / 学生 403 也走统一包络；
- **序列解析回归**：空输入、`1,,0`、非 0/1、行长度不一致、中间空行全部明确拒绝，尾部换行被忽略；
- **重放数值回归**：`[[1,0],[1,1]]` 的最终掌握度与 `next_p_correct` 与 `docs/09` 示例逐位一致。

实测输出：`ALL PASS`（68/68）。

## 9. 演示账号

| 角色 | 用户名 | 口令 | 进入后默认页 |
| --- | --- | --- | --- |
| 学生 | `student_demo` | `KTrackDemo123!` | 我的学情 |
| 教师 | `teacher_demo` | `KTrackDemo123!` | 班级与邀请码 |
| 管理员 | `admin_demo` | `KTrackDemo123!` | 数据看板 |

学生加入班级的演示邀请码：`KT2026`（演示 1 班）。

## 10. W0 存量缺陷的处理（复核回执）

背景：W0 基线（`3924ee6`）的「整班序列重放」页在一次浏览器验收中 7 项检查有 3 项未通过，
构建与前后端镜像均正常。三条缺陷与处理如下。

| 缺陷 | W0 根因 | 现在的位置与验证 |
| --- | --- | --- |
| lint 缺少配置 | `package.json` 有 `eslint` 脚本，仓库里却没有任何 `.eslintrc*`，ESLint 8 直接以 "couldn't find config" 退出 | `frontend/.eslintrc.cjs`（vue3-essential + @typescript-eslint/recommended）；`npm run lint` 为 0 problems |
| 空输入 / `1,,0` 被转成 0 | `line.split(',').map(Number)`，`Number('') === 0`，缺失项静默变成"答错"并参与 BKT 更新 | 新增 `src/utils/sequence.ts`：逐项校验空项、非 0/1、行长度不一致、中间空行，报错定位到「第 N 行第 M 项」；全程不再出现 `Number('')` |
| 请求失败后仍显示旧"最终掌握度" | `catch` 只设置 `error`，从不清空 `result`，上一次结果继续渲染 | `views/ReplayView.vue`：请求前 `result = null`，`catch` 中再次清空；结果区条件是 `result && !error` |

复现命令：

```powershell
cd frontend
npm run lint        # 0 problems
npm run test:mock   # 序列解析 6 条 + 重放数值 5 条断言
```

页面入口：`/replay`（公开路由，无需登录，与 W0 的零门槛验收方式一致）。
接口仍是 `POST /api/v1/analytics/replay`，后端未改动。

顺带修掉一个只在镜像里才会暴露的隐患：生产构建原先依赖 `.env.production`，
而该文件被根 `.gitignore` 的 `.env.*` 规则忽略，`docker build` 出来的前端会回落到 Mock 数据。
现在 `src/api/http.ts` 的默认值按环境区分（dev 开、build 关），镜像构建不再依赖被忽略的文件。
