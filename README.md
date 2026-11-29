# 栖石碑林·拓片登记刷盘窗口

基础设施 / 数据库 · 脏页写回调度与日志保留水位 · 小型纯后端服务

栖石碑林 9 人拓片登记组在交班前核对已写入馆内目录的拓片编号。此前靠人工合并扫描台导出的变更记录、机房同步进度和每个维护窗口的 I/O 配额，常把已写日志当成已刷数据页，忽略重复修改页保留的旧日志，并在预算不足时选错应优先刷写的页。本服务接收按日志序号整理的变更、同步和维护窗口批次，将安全回收的排他水位、延迟页和预留窗口交给馆内档案值守系统。

## 模块

1. 拓片页变更登记
2. 日志落盘进度
3. 维护窗口刷写
4. 日志保留交班

## 核心机制

每个脏页保留首次未刷日志序号 rec_lsn 与最新页序号 page_lsn。每个窗口先排除尚未持久化对应日志的页，再按 rec_lsn、页号排序限额写回。可回收水位取最早脏页 rec_lsn 与已落盘日志序号加一的较小值。

刷写构造确定性数据库页调度模型，业务批次、运行和结果由真实 MySQL 保存。模型使用等大小页、终态整页写回、不跨窗口持有 I/O，无长事务或备库位点输入。

## 启动

```bash
cp .env.example .env
docker compose up --build -d --wait
docker compose exec -T backend python -m scripts.seed_demo
```

API 网关 `http://127.0.0.1:18479`。直接后端端口为 `19479`，数据库端口为 `17979`。
查看 `/health`、`/api/profile` 和 `/openapi.json`。各端口默认仅监听本地回环地址。

| 服务 | 职责 |
|---|---|
| gateway | NGINX API 反向代理 |
| backend | Python 3.11、FastAPI、Pydantic、SQLAlchemy |
| worker | SQL 持久队列、业务执行和运行证据 |
| db | MySQL 8.0 / 输入、任务、证据和审计 |
| redis | Worker 心跳与依赖健康 |

## 演示权限

三个账户共用本地演示密码 `Xuzhe-lab-2026`。关闭 `SEED_DEMO` 后启动时跳过演示种子。
如需接入其他客户端，使用实际配置覆盖示例签名密钥及数据库口令。

| 账户 | 能力 |
|---|---|
| `viewer@demo.local` | 读取输入、任务和下载已完成证据 |
| `operator@demo.local` | 读取并提交输入和执行任务 |
| `admin@demo.local` | 以上权限及读取审计记录 |

## 业务交班剧本

1. 访问 `http://127.0.0.1:18479/health`，确认数据库与 worker 就绪。
2. POST `/api/auth/login` 取得操作员 JWT。随后的鉴权请求使用 `Authorization: Bearer <access_token>`。
3. GET `/api/batches` 获取交班样本 ID，再 GET `/api/batches/{id}` 读取输入和校验和。
4. POST `/api/batches` 保存这次交班快照，请求示例如下。
5. POST `/api/runs` 携带 `{"input_id":"<新批次 ID>"}` 创建后台执行。
6. GET `/api/runs/{id}` 直到状态为 `succeeded`，检查证据。
7. GET `/api/runs/{id}/export` 下载 JSON。管理员可以从 `/api/audit` 查到创建、排队和完成记录。

```json
{
  "label": "交班验证",
  "data": {
    "events": [
      {
        "kind": "write",
        "page": "STELE-A",
        "lsn": 10
      },
      {
        "kind": "write",
        "page": "STELE-B",
        "lsn": 11
      },
      {
        "kind": "sync",
        "durable_lsn": 11
      },
      {
        "kind": "write",
        "page": "STELE-A",
        "lsn": 12
      },
      {
        "kind": "write",
        "page": "STELE-C",
        "lsn": 13
      },
      {
        "kind": "window",
        "label": "17:30 首轮",
        "page_budget": 2
      },
      {
        "kind": "sync",
        "durable_lsn": 13
      },
      {
        "kind": "window",
        "label": "17:45 交接",
        "page_budget": 1
      },
      {
        "kind": "write",
        "page": "STELE-B",
        "lsn": 20
      },
      {
        "kind": "sync",
        "durable_lsn": 20
      },
      {
        "kind": "window",
        "label": "18:00 收班",
        "page_budget": 2
      }
    ]
  }
}
```

## 目录与配置

- `backend/src/domain/` 包含业务规格、输入、样本和机制实现。
- `backend/src/routes/`、`services/`、`repositories/` 对应接口、执行和存取。
- `backend/src/models.py` 定义用户、批次、任务、运行证据与审计表。
- `backend/src/constants.py` 和 OpenAPI 定义角色与运行状态。任务状态依次为 queued、running、succeeded 或 failed。
- `.env.example` 包含回环端口、数据库驱动、Redis 地址、JWT 与 seed 配置。
- 开发时可以用 `docker compose up -d --build backend worker` 单独迭代 Python 服务。BI 或其他下游可读取导出的 JSON。
- 停止并清除本次演示数据使用 `docker compose down -v --remove-orphans`。

## 许可证

本批项目使用 MIT License，见 LICENSE。
