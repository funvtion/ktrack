# 管理员基础管理包

初版日期：2026-11-24。合并评审基线：CNB `master@8a54bd5`。
评审分支：`feat/admin-management-m4`（CNB MR #26）。

## 交付边界

- 用户列表、用户名/姓名搜索、角色筛选、稳定分页、当前班级及状态/注册时间。
- 复用管理员角色分配接口，仍替换全部角色为选定单角色；角色变更与成功审计同一事务提交。界面明确提示替换，刷新筛选结果；修改本人角色后刷新身份并离开管理页。
- 用户、角色、课程、知识点、班级、非软删除题目的真实基础统计。
- 既有审计日志查询，按操作者、动作、北京时间日期筛选和稳定分页；不提供编辑/删除日志接口。
- 管理员工作台接入统计及日志；未接入的指标不伪装为 0。

题库申请审核、版本、发布仍归 A/C；BKT 参数、重建及新作答统计仍归 B/C。本包不改这些业务、数据库迁移链或认证角色体系。
普通用户/教师工作台的未交付接口问题不在本包内。管理员“系统参数”仍未接入真实配置接口。

## 接口

统一前缀 `/api/v1`，Bearer access token；所有接口仅管理员允许，认证依赖实时查询数据库角色。未登录 401、非管理员 403，非法参数 422，沿用既有 `detail` 错误格式。

| 方法 | 路径 | 参数与响应 |
| --- | --- | --- |
| GET | `/users` | `page>=1`；`size=20`，范围 1～100；`keyword` 最长 120；`role=student/teacher/admin` 可省略 |
| PUT | `/users/{user_id}/role` | 既有 `{role}` 请求与 `UserOut` 响应不变；新增同事务审计 |
| GET | `/admin/stats` | 基础计数、未接入指标 null、`generated_at` |
| GET | `/admin/audit-logs` | `page`/`size` 同上；`actor` 最长 120；`action` 最长 64；`from`/`to` 为 YYYY-MM-DD，可分别省略 |

分页响应统一为 `{items,total,page,page_size}`。空查询返回 `items=[]`；页码超过末页仍返回真实 total。
用户按 `created_at DESC,id ASC` 排序，日志按 `created_at DESC,id DESC` 排序。
关键字做去首尾空白、大小写不敏感的字面子串匹配，`%`/`_` 不作为通配符；日志 action 是精确匹配。
日志日期是北京时间自然日，包含结束日，通过 UTC 半开区间比较。
倒置区间、开始日期 `0001-01-01`（转换 UTC 会越界）或结束日期 `9999-12-31`（无法计算次日）返回 422，`detail` 为 `invalid date range`。

用户条目示例：

```json
{
  "id": "10000000-0000-0000-0000-000000000002",
  "username": "teacher_demo",
  "display_name": "演示教师",
  "roles": ["teacher"],
  "classes": ["演示 1 班"],
  "is_active": true,
  "created_at": "2026-11-24T00:00:00Z"
}
```

班级名由成员关系与授课关系取并集、去重排序，不要求教师同时是班级成员。
列表不序列化整个 User ORM，不返回口令散列或任何令牌。

## 统计口径

- `user_count` 含停用账号；三个角色计数按当前角色关联。历史多角色账号可能同时计入多个分类，不能假设角色分类相加总等于账号数。
- `course_count`、`knowledge_point_count`、`class_count` 统计现有记录。
- `question_count` 包含 draft/published/retired，排除软删。
- 单条 SQL 查询各计数，不用多个关联 JOIN 放大行数。
- `attempt_count`、`avg_mastery`、`active_today` 明确为 null，待 B 的正式整卷和统计契约接入。没有使用旧单题 attempts 冒充整卷数，也未实现虚假的“今日活跃”。

## 审计写入与展示契约

角色入口在目标用户行锁内读取旧角色，替换角色并添加如下审计，再共同 commit。任意写入失败整体回滚；并发角色变更按用户行串行，旧→新链可追溯。

```json
{
  "action": "user.role.update",
  "object_type": "user",
  "object_id": "目标用户 UUID",
  "details": {
    "actor_role": "admin",
    "result": "success",
    "before_roles": ["student"],
    "after_roles": ["teacher"]
  }
}
```

只有角色变更在本包新增写审计。请求被拒绝或事务失败，不伪造成功日志；本包不新增独立的失败请求审计流水。
A/B 后续业务可复用 audit_logs，并在 details 明确记录当时 `actor_role` 和 `result`。只读查询不提交/回滚调用方事务。
历史条目缺这些字段时，返回 null，页面显示“未记录”；不根据操作者当前角色推断历史角色。
操作者姓名关联当前用户显示名，用户不存在时显示“操作者已删除或未记录”，不声称是历史姓名快照。

公开响应仅含日志 ID、操作者 ID/显示名/已记录角色、动作、对象、已记录结果、时间及 `detail` 摘要。
摘要仅允许：合法的 before_roles/after_roles、已知状态值 status/previous_status、非负整数 count。
不返回原始 details、任意 payload、答案、口令、令牌或 DSN；未知业务字段忽略，后续需要展示的字段应显式加入允许列表并补验证。

## 与其他成员的文件边界

- 新增独立 `api/admin.py`、`api/admin_schemas.py`、`services/admin.py` 和前端 `api/adminTypes.ts`。
- 不修改 C 的共享 `api/types.ts`、API 总导出、菜单或路由；已有三个管理页面直接接入。
- `api/v1.py` 仅挂载独立 admin router；A 后续新增 router 时保留两方挂载。
- `api/auth.py` 仅向既有角色服务传操作者 ID；`services/auth.py` 仅角色分配增加行锁与审计。
- 评审分支沿用主干的 AuditLog 主键定义。内存测试使用 SQLite Integer 自增，PostgreSQL 使用 BIGINT。本包无模型或迁移文件变更。
- 不向 Apifox 自动导入；本地 `/api/openapi.json` 已包含这些接口，交付后由统一维护人同步已接受的契约。

## 本地使用与验收

保持本机后端、Vite 和 db/cache 运行，关闭 Mock，用 admin_demo 登录：

- `/admin/stats`：基础统计；
- `/admin/users`：查询用户并替换角色；
- `/admin/audit`：查询已记录的审计；
- `/dashboard`：管理员工作台。

服务使用热重载时刷新即可。若未出现接口，请重启本机后端；不要启动旧 api/web 容器占用 8000/5173。

验证命令（仓库根目录）：

```powershell
uv run --no-sync python -m pytest backend/tests/test_admin_basic_api.py backend/tests/test_auth_api.py -q -m "not slow"
uv run --no-sync python -m pytest -m "not slow" --cov -q
uv run --no-sync python -m ruff check backend
uv run --no-sync python -m black --check --workers 1 backend
uv run --no-sync python -m mypy backend/src backend/scripts
uv run --no-sync python -m pylint --rcfile=.pylintrc backend/src/ktrack backend/scripts
```

前端执行 `npm run lint`、`npm run build`、`npm run test:mock`。
真实 PG：先配置 ADMIN_BASIC_PG_URL 指向独立、空的 `*_test` 数据库，再运行 `pytest backend/tests/test_admin_basic_api.py -q`；每项测试创建/清理自己的随机 schema，不操作 public/演示库。

初版本地记录（2026-11-24）：非慢速回归 334 passed、0 failed、0 skipped、3 deselected，覆盖率 78.47%；独立 PG 15 passed；真实浏览器只读检查 6 组通过，无页面 JS 错误。
扩充至 15 名学生后，另完成 4 组真实浏览器检查：学生过滤总数 15、第一页 10 人、第二页 5 人、姓名搜索重置页码及恢复全部 17 个账号。
Ruff、Black 全仓检查（81 文件）、mypy（52 源文件）、Pylint（10.00/10）、内容守卫和 diff --check 均通过；前端 lint/build/68 项 Mock 冒烟通过。构建保留既有大包体积提示，未扩大本包至构建优化。
初版基线的迁移 head 为 `20261103_0006`，本机 PostgreSQL 的 `alembic check` 当时未发现新迁移操作。评审基线的迁移 head 为 `20261123_0008`，本包沿用该迁移链。
相对本轮获取的 A@bce4be3、C@c6abd7e、B@db07041：A 与本包仅共同修改 models.py，仓库外副本三方合并无冲突；C/B 无同名修改文件。这是当前提交的文本预检，不替代成员后续提交后的集成验收。
聚焦管理员+认证早期一轮 58 passed，不与上述回归数字相加。PG 使用 ORM 创建隔离 schema；本包没有新迁移，迁移状态另检查，不能把它写成新增迁移升级验收。
浏览器验证登录、统计、用户列表/搜索/角色筛选、审计空态和工作台；角色写入、失败回滚、并发及实时撤权由隔离 API/PG 用例验证，没有修改演示账号角色。
报告及 JUnit/截图位于仓库外 `测试记录` 下的 `管理员基础包-20261124-*` 和同日浏览器证据文件。
