# 行业信息助手（Industry Information Assistant）

一个面向行业研究场景的 AI 深度研究助手。项目提供 Web 检索、本地知识库、结构化数据分析、图表生成、证据追踪和流式报告输出，并通过 LangGraph 驱动 DeepResearch V2 的完整研究流程。

> 当前状态：DeepResearch 已统一使用 V2 执行链。旧 V1 研究任务仅保留已完成历史记录的只读兼容，不再参与新任务执行，也不能从旧状态恢复运行。

## 核心能力

- **六 Agent 协作**：Architect、Scout、Data Analyst、Code Wizard、Writer、Critic 分工完成规划、检索、分析、写作和审阅。
- **持久化工作流**：使用 LangGraph `StateGraph` 与 PostgreSQL Checkpointer 保存权威执行状态，支持任务恢复和历史查询。
- **安全取消**：取消请求持久化到 Redis，在 Agent 执行边界协作终止，并在检查点确认后清理取消标记。
- **假设—证据研究**：对证据的支持、反驳、强度和来源进行结构化归集，以确定性规则聚合假设状态。
- **质量与溯源**：按章节路由证据、识别证据缺口、校验引用并生成来源列表。
- **隔离分析**：数据和代码分析任务通过独立 Sandbox Worker 执行，支持超时及取消。
- **多源信息**：支持 Web 搜索、本地知识库、文档解析、数据库探索、Text2SQL 和行业资讯。
- **实时交互**：研究过程通过 SSE 流式返回，前端可展示阶段进度、研究日志、图表和最终报告。

## V2 架构概览

```mermaid
flowchart LR
    UI[React 前端] -->|SSE / REST| API[FastAPI]
    API --> RT[DeepResearch Runtime]
    RT --> LG[LangGraph StateGraph]
    LG --> A[Architect]
    A --> S[Scout]
    S --> DA[Data Analyst]
    DA --> CW[Code Wizard]
    CW --> W[Writer]
    W --> C[Critic]
    C -->|通过| OUT[研究报告]
    C -->|补充研究 / 修订| S
    LG <--> PG[(PostgreSQL Checkpoints)]
    LG <--> R[(Redis Cancellation)]
    CW --> SB[Sandbox Worker]
```

DeepResearch Runtime 在 FastAPI lifespan 中初始化。PostgreSQL Checkpointer 是运行 V2 的强制依赖；初始化失败时服务会中止启动，不会降级到内存检查点。

## 技术栈

| 层级 | 主要技术 |
| --- | --- |
| 前端 | React 19、TypeScript、Vite、Ant Design、ECharts |
| API | FastAPI、SSE、Pydantic |
| Agent 编排 | LangGraph、OpenAI-compatible LLM API |
| 数据存储 | PostgreSQL、Redis、Milvus、Elasticsearch、MinIO |
| 数据处理 | Pandas、XGBoost、文档解析与向量检索组件 |

## 项目结构

```text
industry_information_assistant/
├── backend/
│   ├── app/
│   │   ├── core/                    # 数据库、Redis 等基础设施
│   │   ├── models/                  # SQLAlchemy 业务模型
│   │   ├── router/                  # FastAPI 路由
│   │   ├── service/
│   │   │   └── deep_research_v2/   # LangGraph、Agents、质量链路与 Sandbox
│   │   ├── tests/                   # 后端回归测试
│   │   └── app_main.py              # 后端入口
│   ├── .env.example
│   └── requirements.txt
├── frontend/                        # React Web 客户端
├── docker-compose.yml               # PostgreSQL、Redis、Milvus 等中间件
└── start-services.sh                # 中间件管理脚本
```

## 环境要求

- Docker 20+ 与 Docker Compose
- Python 3.11+（注意：langgraph 1.2.x 的 async streaming 在 Python 3.10 下不可用，会报 `Called get_config outside of a runnable context`）
- Node.js 18+、npm 9+

## 快速启动

### 1. 启动基础服务

在项目根目录执行：

```bash
chmod +x start-services.sh
./start-services.sh start
```

也可以直接使用：

```bash
docker compose up -d
docker compose ps
```

默认启动 PostgreSQL、Redis、Milvus、MinIO、etcd 和 Elasticsearch。首次拉取镜像及服务健康检查可能需要一些时间。

### 2. 配置并启动后端

```bash
cd backend
cp .env.example .env
```

至少填写 LLM 和搜索服务配置，并确保 PostgreSQL 密码与 `docker-compose.yml` 保持一致：

```env
DASHSCOPE_API_KEY=your-dashscope-api-key
DASHSCOPE_BASE_URL=your-compatible-api-base-url
OPENAI_MODEL=qwen3-max
BOCHA_API_KEY=your-bocha-api-key

POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_USER=postgres
POSTGRES_PASSWORD=postgres123
POSTGRES_DB=industry_assistant

REDIS_HOST=localhost
REDIS_PORT=6379
JWT_SECRET_KEY=replace-with-a-random-secret
```

安装依赖并启动：

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app/app_main.py
```

后端默认地址为 `http://localhost:8000`，OpenAPI 文档位于 `http://localhost:8000/docs`。

### 3. 配置并启动前端

开发环境可将 API 地址直接指向本地后端：

```bash
cd frontend
printf 'VITE_API_BASE=http://localhost:8000\nVITE_API_PROXY=http://localhost:8000\n' > .env
npm install --legacy-peer-deps
npm run dev
```

前端开发服务器默认运行在 `http://localhost:5183`。

> `.env` 已被 Git 忽略。不要提交真实 API Key、数据库密码或 JWT Secret。

## 主要环境变量

| 变量 | 必需 | 用途 |
| --- | --- | --- |
| `DASHSCOPE_API_KEY` | 是 | LLM 与 Embedding 服务 |
| `DASHSCOPE_BASE_URL` | 是 | OpenAI-compatible API 地址 |
| `OPENAI_MODEL` | 是 | 默认模型名称 |
| `BOCHA_API_KEY` | Web 研究需要 | 博查搜索 API |
| `POSTGRES_*` | 是 | 业务数据及 LangGraph Checkpoint |
| `REDIS_HOST` / `REDIS_PORT` | 是 | 缓存与持久化取消信号 |
| `JWT_SECRET_KEY` | 是 | 用户认证签名密钥 |
| `MILVUS_HOST` / `MILVUS_PORT` | 本地知识库需要 | 向量检索服务 |
| `DOCMIND_ACCESS_KEY_*` | 可选 | DocMind 文档解析 |
| `OPENROUTER_API_KEY` | 可选 | 多模型网关 |

完整示例见 [`backend/.env.example`](backend/.env.example)。

## DeepResearch API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/research/stream` | 创建 V2 研究任务并返回 SSE 流 |
| `GET` | `/research/stream` | V2 流式研究兼容入口 |
| `POST` | `/research/cancel/{session_id}` | 请求取消当前用户的研究任务 |
| `POST` | `/research/resume/{session_id}` | 从官方 LangGraph Checkpoint 恢复 |
| `GET` | `/research/checkpoint/{session_id}` | 获取最新 UI 投影状态 |
| `GET` | `/research/checkpoints` | 列出当前用户的研究记录 |
| `DELETE` | `/research/checkpoint/{session_id}` | 删除当前用户的研究记录与状态 |

取消、恢复、查询和删除接口需要 `Authorization: Bearer <token>`。使用本地知识库时也会校验知识库所有权。

研究请求示例：

```json
{
  "query": "安责险在矿山行业的应用现状、主要挑战和改进建议是什么？",
  "max_iterations": 3,
  "search_modes": ["web"]
}
```

## 测试

在项目根目录运行 V2 核心回归测试：

```bash
PYTHONPATH=backend python -m unittest \
  backend.app.tests.test_v1_execution_cleanup \
  backend.app.tests.test_deep_research_v2_cancellation \
  backend.app.tests.test_deep_research_v2_graph \
  backend.app.tests.test_hypothesis_evidence_v2
```

PostgreSQL 持久化相关测试：

```bash
PYTHONPATH=backend python -m unittest \
  backend.app.tests.test_deep_research_v2_postgres
```

全量测试入口：

```bash
PYTHONPATH=backend python -m unittest discover \
  -s backend/app/tests -p 'test_*.py'
```

## 服务管理

```bash
./start-services.sh status
./start-services.sh logs
./start-services.sh restart
./start-services.sh stop
```

`./start-services.sh clean` 会删除数据库、缓存和向量数据卷，请仅在确认不需要现有数据时使用。

## 当前边界

- V2 恢复只接受官方 LangGraph PostgreSQL Checkpoint；旧 V1 历史记录不可恢复执行。
- Critic 执行的是报告与内部已知证据的一致性检查，不等同于重新访问原始来源进行独立事实核查。
- 生产部署前应限制 CORS、替换所有默认凭据，并为 PostgreSQL、Redis、MinIO 和 Elasticsearch 配置访问控制。
