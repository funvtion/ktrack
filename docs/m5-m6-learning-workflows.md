# M5 错题诊断与 M6 学情分析

使用 `?mock=0` 打开真实页面。先把 PostgreSQL 升级到 Alembic `20261125_0009`。评审基线为含 MR #25、#26、#27 的主干 `7e798d9`。

## M5 错题本、订正和推荐

- 正式试卷判分时，答错或漏答的题进入错题本。同一学生和来源题只保留一条，最近一次答错或漏答更新快照来源并重新打开错题。升级会从已有正式判分明细补录。
- 错题使用提交时冻结的题目快照。学生可以管理自己的错题，教师可为自己当前所教班级中本次发布覆盖的学生标记错因、查询分布和查看解析。分布的分母包含未归类错题。
- 订正沿用 M4 的题型判分。学生须属于该课程的班级。同一错题的同一幂等键与答案重复提交只产生一条订正和一条 BKT 事件。错误订正也会提供一次学习观测。订正追加的观测参与重放、重建和学情统计，正式试卷得分保持提交时的值。
- 推荐范围为学生目前所在班级的课程。候选排除已作答、未发布、停用、软删除、未达到前驱阈值和掌握度达到 60% 的题目。先比较知识点掌握度，再按错因与目标难度的差距排序。返回题面和理由。推荐页可跳到课程内的正式练习。
- 解析与推荐理由默认离线。命中 JSONL cassette 时回放，未命中时输出模板并标明来源。设置 `LLM_PROVIDER=record` 可把新解析写入 `LLM_CASSETTE_PATH`，使用 `replay` 可复验。请求哈希用于缓存，录制不含账号标识与作答内容。运行多个实例时用专门的离线录制环境生成 cassette，再让其他实例只读回放。

| 接口（前缀 `/api/v1`） | 参数和响应 |
| --- | --- |
| `GET /wrong-questions` | 学生本人，`page`、`size`、`knowledge_id`、`cause`、`status` 可选，返回分页和题面 |
| `GET /students/{id}/wrong-questions` | 教师选择正在授课的 `class_id`，查看本班发布所产生的错题 |
| `PUT /wrong-questions/{id}/cause` | `{cause}`，返回更新后的错题 |
| `POST /wrong-questions/{id}/retry` | `{answer: string[], idempotency_key}`，选项题提交完整选项字符串，判断题提交 `["true"]` 或 `["false"]`，返回判分和掌握度变化 |
| `POST /wrong-questions/{id}/explanation` | 返回离线提示 `text`、有则返回发布时的 `reference_explanation`，以及 `provider` 和 `request_hash` |
| `GET /students/{id}/error-stats` | 错因与知识点分布 |
| `GET /students/{id}/recommend-next` | 学生本人，可选 `course_id`，返回一题或 `null` |
| `GET /recommend` | 学生本人，可选 `course_id`，`limit` 1–50，返回候选列表 |

## M6 实时学情与 CSV 归档

- 教师读取当前授课班级，管理员可读取所有班级，学生只读本人学习曲线。班级学情按当前学生名单和面向该班发布的正式作答汇总。空掌握度单元格为 `null`。
- 班级成绩按“试卷得分 ÷ 试卷满分 × 100”折算，班级平均分和及格率按有效正式提交计算，60 分及格。零分值试卷不参与折算。排名按学生平均分排序，相同成绩并列。
- 学习曲线在北京时间自然日内取每知识点最后一次观测。“平均”是当天有观测的知识点的平均；图上空值表示该知识点当天没有观测。
- 管理员看板接入正式试卷提交量、学生知识点最新快照平均值和今日提交人数。审计沿用既有日志查询，覆盖角色修改、课程写操作、题库写操作、组卷草稿与发布，以及 CSV 归档导入。
- 班级 CSV 支持导出、回导和再次下载。CSV 回导保存独立归档，不进入正式作答、BKT 和实时看板。重复导入同内容复用归档。跨班、非当前班级学生、非本课程知识点和非法数据整批返回 422。

| 接口（前缀 `/api/v1`） | 参数和响应 |
| --- | --- |
| `GET /classes/{id}/mastery-table` | 班级学生、知识点和掌握度单元格 |
| `GET /classes/{id}/grade-summary` | 班级统计和排名 |
| `GET /students/{id}/learning-curve` | `days` 1–365，可选 `class_id` 限定到指定教学班 |
| `GET /export/class.csv?class_id={id}` | UTF-8 学情 CSV |
| `POST /import` | `{class_id, csv}`，文件最大 2 MB，返回归档 ID、导入行数和跳过行数 |
| `GET /classes/{id}/learning-archives` | 最近 100 份归档 |
| `GET /classes/{id}/learning-archives/{archive_id}.csv` | 下载保存的归档 |

## 迁移与验证

迁移 `0009` 新增 `official_wrong_questions`、`wrong_question_retries` 与 `learning_archives`。BKT 事件必须恰好关联一份正式判分明细或一份订正记录。已有正式作答、快照和旧表可继续读取。已产生归档、订正或错因标注的数据库会拒绝降级，回退时使用发布前备份。

产品范围按需求池的 Must 和 Should 交付，班级掌握度使用带文字数值的着色矩阵。整套推荐、相似错题组和 Excel/PDF 导出仍为 Could。

后端验收可运行 `uv run --no-sync python -m pytest backend/tests/test_m4_api.py -q`。设置 `KTRACK_LEARNING_PG_URL` 指向隔离的 `*_test` 数据库后用同一命令复验 PostgreSQL，测试为每个用例创建独立 schema。

真实页面验收路径为学生提交正式卷、打开错题本标记并订正、查看解析和曲线，再由教师在班级学情中导出、导入、下载归档并复核实时成绩。管理员可在数据看板和日志页面复核作答量与归档审计。
