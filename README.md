# DeepResearch

基于 LangGraph 的多智能体深度研究与证据约束报告生成系统。

DeepResearch 把一次开放式的 Research Question 变成一条有约束的执行链：**Planning → Retrieval → Evidence → Data/Code Analysis → Report Composition → Critic → Revision / Re-research**。区别于普通 Agent Demo 的核心设计是：模型可以生成任何文本，但只有**通过确定性校验链**的引用、数字、图表与结论才能进入最终 artifact。

> 当前状态：DeepResearch 统一使用 V2 执行链。旧 V1 研究任务仅保留已完成历史记录的只读兼容，不参与新任务执行，也不能从旧状态恢复运行。

---

## 1. 项目亮点

### LangGraph Durable Execution

主流程不是简单的 Agent 调用链，而是编译后的 `StateGraph`：节点状态经 `conditional_edges` 路由（complete / revise / re_research），通过 `astream(stream_mode=["custom", "updates"])` 输出 SSE 事件；权威执行状态由 **AsyncPostgresSaver** 持久化，`thread_id = session_id`，支持同 thread 的 durable resume。初始化失败时服务会中止启动，不会降级到内存检查点。

### Evidence / Hypothesis V2

- **Fact 是 canonical evidence**：只有 Fact 可以携带 citation authority。
- **Hypothesis 只是研究推理结构**：support/refute 证据、credibility × evidence-strength 的确定性聚合，输出 SUPPORTED / REFUTED / CONTESTED / UNVERIFIED 四态。
- 设计目标是 anti-confirmation-bias：同源证据不能重复投票、独立来源计数、refute 有明确通道，而不是"让 AI 自动证明假设"。

### Local RAG V2

真实检索链：**Document → Structure-aware Chunk → Dense + BM25 → RRF 融合 → Reranker → Evidence → Provenance**。摄入侧为 Durable Ingestion：**DocMind 解析 → PostgreSQL canonical state → Milvus derived index**，解析状态可恢复、可重试。

### Sandbox Execution

CodeWizard 生成的代码在**独立 worker subprocess** 中执行，施加 timeout、内存（`RLIMIT_AS`）、CPU 时间（`RLIMIT_CPU`）、stdout/stderr 上限与受限执行环境。需要明确：这是 **resource/process containment**，不是 hardened VM/container security boundary。

### Writer V2（Evidence-Scoped Writing）

写作链路：**Research Synthesis → Narrative Planner → Section Packet Builder → Evidence-Scoped Section Writer → Global Editor → Targeted Rewrite → Deterministic Composer → Critic**。

核心原则：**Global understanding ≠ Global write permission**。

- Narrative Planner 只编排计划，不创造事实；
- Section Writer 只拥有本节的 evidence/chart allowlist；
- citation provenance 由程序绑定，marker 局部数字必须由对应 evidence lineage 授权；
- chart 必须通过 programmatic 验证的 figure manifest 才能进入报告；
- Targeted Rewrite 只改目标章节，untouched sections byte-for-byte 不变；
- Global Editor 只产出白名单内的结构化 actions，不拥有全文自由改写权。

### Critic & Revision Loop

Critic 对最终 artifact 做内部一致性审核，路由：

```
Critic → COMPLETE
       → REVISE（Targeted Rewrite）
       → RE_RESEARCH（补充检索后重写）
```

Issue lifecycle：`OPEN → ADDRESSED → VERIFIED → RESOLVED`。Writer 只能 address，Critic 才能 verify/resolve。

### Cancellation / Resume

取消意图持久化到 **Redis**，在 LangGraph node boundary 协作终止；`ResearchState.cancelled` 确认后清理取消标记并保存 checkpoint。恢复走官方 Postgres checkpoint，取消中的任务 resume 后直接短路，不会从头重跑。

---

## 2. Architecture

```mermaid
flowchart LR
    UI[React 前端] -->|SSE / REST| API[FastAPI]
    API --> RT[DeepResearch Runtime]
    RT --> LG[LangGraph StateGraph]
    LG --> A[Architect]
    A --> S[Scout]
    S --> DA[DataAnalyst]
    DA --> CW[CodeWizard]
    CW --> WV2[Writer V2]
    WV2 --> C[Critic]

    C -->|complete| OUT[最终报告]
    C -->|revise| WV2
    C -->|re_research| S

    LG <--> PG[(PostgreSQL Checkpoints)]
    LG <--> RD[(Redis Cancellation)]
    S --> RAG[Local RAG / Web Search]
    RAG --> MV[(Milvus)]
    CW --> SB[Sandbox Worker]
```

---

## 3. Writer V2 Architecture

```mermaid
flowchart LR
    RS[ResearchState] --> SYN[Synthesis]
    SYN --> NP[Narrative Planner]
    NP --> PK[Section Packet Builder]
    PK --> SW[Evidence-Scoped Section Writer]
    SW --> GE[Global Editor]
    GE --> TR[Targeted Rewrite]
    TR --> DC[Deterministic Composer]
    DC --> FA[最终 Artifact]
    CR[Critic] -->|issues| GE
    CR --> FA
```

---

## 4. Evidence Authority Model

**Retrieval permission ≠ Citation permission。**

| Artifact | Citation Authority |
| --- | --- |
| Fact | 可成为 canonical citation source |
| DataPoint / Insight / Derived Artifact | 只能通过 `input_evidence_ids` lineage 继承 citation authority |
| Hypothesis | **不具有** citation authority |
| Chart | presentation artifact，不是 evidence source |

配套的确定性 guard：

- 引用 marker 的渲染只接受 provenance allowlist 内的证据 ID；
- claim/marker 局部的数字必须由对应证据及其 lineage 授权（不允许"数字来自证据 A，却只引用证据 B"）；
- chart 数据必须与所选输入记录的 category/value 配对一致（multiplicity 保留），title/caption 不得携带 lineage 之外的新数字；
- 摘要/结论等 chart-forbidden 面无法渲染图表。

---

## 5. Project Structure

```text
backend/app/service/deep_research_v2/
├── agents/               # Architect / Scout / DataAnalyst / CodeWizard / Writer / Critic
├── reporting/            # Synthesis、Narrative Planner、Section Packet/Writer、Global Editor、Composer、Figure Binding
├── execution/            # Sandbox runner 与受限 worker
├── graph.py              # LangGraph StateGraph：节点、条件边、checkpoint、SSE 事件
├── runtime.py            # FastAPI lifespan 中的 Postgres checkpointer 与编译图
├── state.py              # ResearchState（LangGraph 状态契约）
├── quality_pipeline.py   # CitationResolver、确定性 composer、chart marker 契约
├── evidence.py           # Hypothesis/Evidence V2 聚合与可信度评分
├── transition_layer.py   # 章节间过渡的确定性管理
├── transition_generator.py
└── cancellation.py       # Redis 取消意图与边界协作取消
```

Local RAG 与摄入位于 `backend/app/service/local_rag/`（retrieval / ingestion / access）。

---

## 6. Runtime Flow

FastAPI lifespan 启动时：`DeepResearchRuntime` 创建 Postgres 连接池与 `AsyncPostgresSaver`，编译 StateGraph。`/research/stream` 通过 `graph.astream` 逐事件输出 SSE，并在每个 node boundary 持久化 checkpoint。

- **新任务**：`graph_input = create_initial_state(...)`，`thread_id = session_id`；
- **Resume**：`graph_input = None`，同一 `thread_id` 从官方 checkpoint 恢复；COMPLETED 直接返回最终结果，取消中的任务直接短路。

---

## 7. Quick Start

### 环境要求

- Docker 20+ 与 Docker Compose
- **Python 3.11+**（LangGraph 1.2.x 的 async streaming + `get_stream_writer()` 在 Python 3.10 实测不可用，会报 `Called get_config outside of a runnable context`）
- Node.js 18+、npm 9+

### 1. 启动基础服务

```bash
./start-services.sh start        # 或 docker compose up -d
docker compose ps
```

默认启动 PostgreSQL、Redis、Milvus、MinIO 与 etcd。**Redis 映射在宿主机 6380（容器内 6379）**，避免与宿主机 6379 上的其它项目冲突；backend 通过 `REDIS_PORT` 环境变量读取。

### 2. 配置并启动后端

```bash
cd backend
cp .env.example .env   # 至少填写 DASHSCOPE_API_KEY / BOCHA_API_KEY，并核对数据库密码
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app/app_main.py
```

后端默认 `http://localhost:8000`，OpenAPI 文档在 `/docs`。

### 3. 配置并启动前端

```bash
cd frontend
printf 'VITE_API_BASE=http://localhost:8000\nVITE_API_PROXY=http://localhost:8000\n' > .env
npm install --legacy-peer-deps
npm run dev   # 默认 http://localhost:5183
```

> `.env` 已被 Git 忽略。不要提交真实 API Key、数据库密码或 JWT Secret。

### 主要环境变量

| 变量 | 必需 | 用途 |
| --- | --- | --- |
| `DASHSCOPE_API_KEY` | 是 | LLM 与 Embedding（百炼 OpenAI 兼容端点） |
| `DASHSCOPE_BASE_URL` | 是 | OpenAI-compatible API 地址（默认 `https://dashscope.aliyuncs.com/compatible-mode/v1`） |
| `BOCHA_API_KEY` | Web 研究需要 | 博查搜索 API（需有效套餐配额） |
| `POSTGRES_*` | 是 | 业务数据及 LangGraph Checkpoint |
| `REDIS_HOST` / `REDIS_PORT` | 是 | 缓存与持久化取消信号（默认 `localhost:6380`） |
| `JWT_SECRET_KEY` | 是 | 用户认证签名密钥 |
| `MILVUS_HOST` / `MILVUS_PORT` | 本地知识库需要 | 向量检索服务 |
| `DOCMIND_ACCESS_KEY_*` | 可选 | DocMind 文档解析 |

完整示例见 [`backend/.env.example`](backend/.env.example)。

### DeepResearch API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/research/stream` | 创建 V2 研究任务并返回 SSE 流 |
| `GET` | `/research/stream` | V2 流式研究兼容入口 |
| `POST` | `/research/cancel/{session_id}` | 请求取消当前用户的研究任务 |
| `POST` | `/research/resume/{session_id}` | 从官方 LangGraph Checkpoint 恢复 |
| `GET` | `/research/checkpoint/{session_id}` | 获取最新 UI 投影状态 |
| `GET` | `/research/checkpoints` | 列出当前用户的研究记录 |
| `DELETE` | `/research/checkpoint/{session_id}` | 删除当前用户的研究记录与状态 |

研究请求示例：

```json
{
  "query": "安责险在矿山行业的应用现状、主要挑战和改进建议是什么？",
  "max_iterations": 3,
  "search_modes": ["web"]
}
```

---

## 8. Testing / Validation

最近一次 Integration Validation（Python 3.11）：

- Writer V2 / quality 相关 targeted backend：**140 passed / 0 failed**；
- 完整 backend suite：**168 passed / 1 pre-existing suite-order test issue**（postgres 单测单独运行全部通过，full-suite 下存在 SQLAlchemy mapper 导入顺序串扰）；
- Writer V2 七项 release blocker 的针对性回归测试全部通过；
- frontend production build 通过（存在 pre-existing strict TypeScript debt，见 Known Limitations）；
- 真实 E2E 已成功跑通：`planning → research → data/code → Writer V2 → Critic → re_research → rewrite → final report`，并验证 checkpoint / resume / cancellation。

**必须说明**：该次真实 E2E 中 BOCHA 当前账户套餐配额不足，检索阶段返回 0 条结果；报告因此按设计如实标注证据缺口，chart/citation 的真实外部数据展示仍需有效搜索配额。核心链路已完成 Integration Validation，但整体状态不宣称为 RELEASE_READY。

---

## 9. Known Limitations

- **BOCHA 搜索**需要有效套餐配额，否则 Web 检索返回 0 结果；
- `call_llm` 目前缺少完整的 request-level timeout / retry policy，外部网关挂起时可能长时间阻塞；
- frontend 存在 pre-existing strict TypeScript debt（22 个历史错误，与 Writer V2 无关）；
- Sandbox 是 resource/process containment，不是 hardened VM/container security boundary；
- Critic 执行的是报告与内部已知证据的一致性检查，不等同于重新访问原始来源进行独立事实核查。

---

## 10. Tech Stack

**Backend**：Python 3.11+、FastAPI、LangGraph、PostgreSQL（业务数据 + checkpoint）、Redis（缓存 + 取消信号）、Milvus（向量检索）、MinIO（Milvus 对象存储）、ECharts 数据管线（chart option 校验与前端渲染）。

**LLM / Retrieval**：DashScope / OpenAI-compatible API、Bocha Web Search、Dense retrieval、BM25、RRF、DashScope Reranker、DocMind 文档解析。

**Frontend**：React 19、TypeScript、Vite、Ant Design、ECharts。

**Infra**：Docker Compose（`docker-compose.yml` + `start-services.sh`）。

---

## 服务管理

```bash
./start-services.sh status
./start-services.sh logs
./start-services.sh restart
./start-services.sh stop
```

`./start-services.sh clean` 会删除数据库、缓存和向量数据卷，请仅在确认不需要现有数据时使用。
