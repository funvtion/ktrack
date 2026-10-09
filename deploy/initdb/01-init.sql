-- compose 首次启动时由 postgres 官方镜像的 docker-entrypoint-initdb.d 自动执行。
-- 只在数据卷为空时跑一次；改了本文件要 make down-clean 才会重新生效。

-- 测试库：pytest 集成用例连它，避免污染开发库
CREATE DATABASE ktrack_test OWNER ktrack;

-- 开发期兜底，防止某个查询把演示环境拖死
ALTER ROLE ktrack SET statement_timeout = '30s';
ALTER ROLE ktrack SET idle_in_transaction_session_timeout = '60s';
