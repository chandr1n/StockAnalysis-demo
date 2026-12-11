# TradingAgents-MCPmode

> 基于 MCP 工具的多智能体交易分析系统 · DDD 重构版

TradingAgents-MCPmode 集成了 [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) 工具，通过 15 个专业化智能体协作完成股票分析：从公司信息获取、多维度分析、多空辩论，到风险评审，最终输出可执行的投资决策与风险建议。系统提供 FastAPI + Vue 3 的 Web 监控台、Streamlit 控制台与命令行三种使用方式。

## ✨ 功能特性

- **多智能体协作**：7 个分析师并行 + 2 个研究员辩论 + 研究经理 / 交易员 + 3 个风险分析师辩论 + 风险经理，共 15 个智能体。
- **双辩论机制**：看涨/看跌投资辩论、激进/保守/中性风险辩论，轮次可在前端或请求参数中动态设置。
- **MCP 工具集成**：支持 streamable HTTP MCP 服务器；按智能体粒度控制工具权限，另有全局开关。
- **多市场支持**：美股（US）、A 股（CN）、港股（HK），支持自然语言查询。
- **历史分析检索（RAG）**：将历史分析会话向量化存入 Milvus，分析师可检索相似历史观点（bge-m3 本地 embedding，可回退 Ollama）。
- **Web 监控台**：Vue 3 + Vite 构建，实时展示流水线进度、各智能体输出与最终决策。
- **多用户与鉴权**：JWT（HS256）+ bcrypt，任务按用户隔离并限制并发。
- **完整的会话与导出**：会话持久化到 MySQL（可回退 JSON），报告支持 Markdown / PDF / DOCX 导出。
- **可选的异步执行**：RabbitMQ 投递任务，独立 Worker 消费执行；Redis 缓存 RAG 检索结果。

## 🏗️ 系统架构

### 智能体组织结构

```
分析师团队（并行）
├── CompanyOverviewAnalyst  公司概述分析师
├── MarketAnalyst           市场分析师
├── SentimentAnalyst        情绪分析师
├── NewsAnalyst             新闻分析师
├── FundamentalsAnalyst     基本面分析师
├── ShareholderAnalyst      股东分析师
└── ProductAnalyst          产品业务分析师

研究员团队
├── BullResearcher          看涨研究员
└── BearResearcher          看跌研究员

管理层
├── ResearchManager         研究经理
└── Trader                  交易员

风险管理团队
├── AggressiveRiskAnalyst   激进风险分析师
├── SafeRiskAnalyst         保守风险分析师
├── NeutralRiskAnalyst      中性风险分析师
└── RiskManager             风险经理
```

### 工作流

```mermaid
flowchart TD
    U[用户查询] --> A0[公司概述分析师]
    A0 --> P[6 个分析师并行分析]
    P --> B1[看涨研究员]
    B1 --> B2[看跌研究员]
    B2 -.->|投资辩论循环| B1
    B2 --> RM[研究经理]
    RM --> T[交易员]
    T --> R1[激进风险分析师]
    R1 --> R2[保守风险分析师]
    R2 --> R3[中性风险分析师]
    R3 -.->|风险辩论循环| R1
    R1 --> D[风险经理]
    R2 --> D
    R3 --> D
    D --> O[最终交易决策]
```

### 分层架构

```
presentation  →  FastAPI / CLI / Streamlit / Vue 3
      ↓
application   →  分析、任务、认证、RAG、导出、查询等用例
      ↓
domain        →  领域模型、提示词、仓储接口、工作流策略
      ↑
infrastructure→  LLM、MCP、LangGraph、MySQL/SQLite、Redis、RabbitMQ、RAG
```

## 🧰 技术栈

| 分类 | 选型 |
|---|---|
| 大模型 | 任意 OpenAI 兼容接口（默认示例：DeepSeek） |
| 智能体编排 | LangChain + LangGraph + langchain-mcp-adapters |
| MCP | streamable HTTP |
| HTTP API | FastAPI + Uvicorn |
| 前端 | Vue 3 + Vite |
| 控制台 | Streamlit（可选） |
| 会话/用户存储 | MySQL（默认）；JSON 文件回退 |
| 任务表 | SQLite |
| 缓存 | Redis（可选，不可用时自动跳过） |
| 消息队列 | RabbitMQ（API 异步执行任务） |
| 向量检索 | Milvus + bge-m3（可选） |
| 鉴权 | JWT HS256 + bcrypt |

## 📁 目录结构

```
.
├── main.py                       # CLI 入口
├── web_app.py                    # Streamlit 控制台入口
├── .env.example                  # 环境变量示例（复制为 .env）
├── mcp_config.json.example       # MCP 配置示例（复制为 mcp_config.json）
├── requirements.txt              # 基础依赖
├── requirements-rag.txt          # RAG 可选依赖
├── src/
│   ├── domain/                   # 领域模型、提示词、仓储接口、工作流策略
│   ├── application/              # 用例：分析、任务、认证、RAG、导出、查询
│   ├── infrastructure/           # LLM、MCP、LangGraph、存储、缓存、队列、RAG
│   ├── presentation/             # FastAPI、CLI、Streamlit、Vue 3 前端
│   ├── reports/                  # 报告转换（Markdown / PDF / DOCX）
│   └── tests/                    # 测试与黄金样本
├── data/                         # 运行时数据（已 gitignore）
└── markdown_reports/             # 导出的分析报告（已 gitignore）
```

## 🚀 快速开始

### 环境要求

- Python 3.10+
- Node.js 18+（构建 / 开发前端时需要）
- MySQL 8+、RabbitMQ 3.x（运行 Web API 时需要）
- Redis、Milvus（可选，分别用于检索缓存与 RAG）

### 1. 安装依赖

```bash
git clone <你的仓库地址>
cd TradingAgents-MCPmode
pip install -r requirements.txt
```

如需历史分析检索（RAG）：

```bash
pip install -r requirements-rag.txt
```

### 2. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env`，至少填写：

```env
LLM_API_KEY=你的_API_Key
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-chat
```

生产环境务必生成独立的认证密钥：

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

将输出填入 `AUTH_SECRET`。

### 3. 配置 MCP 工具

```bash
cp mcp_config.json.example mcp_config.json
```

按需填写服务地址与令牌（注意顶层键是 `servers`）：

```json
{
  "servers": {
    "finance-mcp": {
      "transport": "streamable_http",
      "url": "https://your-mcp-server/mcp",
      "timeout": 600,
      "headers": {
        "X-Tushare-Token": "你的令牌"
      }
    }
  }
}
```

`MCP_ENABLED=false` 时不会连接任何 MCP 服务器，所有智能体降级为无工具模式。

### 4. 启动

#### 方式 A：一体化部署（推荐）

先构建前端产物，再由 FastAPI 直接托管：

```bash
cd src/presentation/frontend
npm install
npm run build
cd -

# 终端 1：API 服务
uvicorn src.presentation.api.main:app --host 0.0.0.0 --port 8000

# 终端 2：任务 Worker
python -m src.infrastructure.execution.worker --concurrency 1
```

浏览器访问 `http://localhost:8000`，接口文档见 `http://localhost:8000/docs`。

#### 方式 B：前后端分离开发

```bash
# 终端 1：API
uvicorn src.presentation.api.main:app --port 8000

# 终端 2：Worker
python -m src.infrastructure.execution.worker --concurrency 1

# 终端 3：Vite 开发服务器（5173，自动代理 /api 与 /healthz 到 8000）
cd src/presentation/frontend
npm install
npm run dev
```

开发时访问 `http://localhost:5173`。

#### 方式 C：Streamlit 控制台（可选）

```bash
# 需先启动 API 服务
streamlit run web_app.py
```

访问 `http://localhost:8501`。控制台通过 `TA_API_BASE`（默认 `http://127.0.0.1:8000`）连接 API。

#### 方式 D：命令行

CLI 直接调用 LLM / MCP，不依赖 API 与 Worker：

```bash
python main.py -c "分析苹果公司股票"   # 单次分析
python main.py                        # 交互模式
```

## ⚙️ 配置说明

常用环境变量（完整示例见 [.env.example](.env.example)）：

| 变量 | 说明 | 默认 |
|---|---|---|
| `LLM_API_KEY` | 大模型 API Key，必填 | — |
| `LLM_BASE_URL` | OpenAI 兼容接口地址 | — |
| `LLM_MODEL` | 模型名称 | — |
| `LLM_TEMPERATURE` / `LLM_MAX_TOKENS` | 采样温度 / 单次最大 token | `0.1` / `4000` |
| `MCP_ENABLED` | MCP 总开关 | `true` |
| `<AGENT>_MCP_ENABLED` | 单个智能体的 MCP 权限，如 `MARKET_ANALYST_MCP_ENABLED` | `false` |
| `MAX_DEBATE_ROUNDS` / `MAX_RISK_DEBATE_ROUNDS` | 默认投资 / 风险辩论轮次 | `3` / `2` |
| `MAX_CONCURRENT_ANALYSIS` | 全局并发分析任务上限 | `2` |
| `MYSQL_HOST` / `MYSQL_PORT` / `MYSQL_USER` / `MYSQL_PASSWORD` / `MYSQL_DATABASE` | MySQL 会话存储 | — |
| `SESSION_STORE` | 会话后端：`mysql` 或 `json` | `json` |
| `AUTH_ENABLED` | 鉴权总开关；关闭后以匿名模式运行，仅限本机开发 | `true` |
| `AUTH_SECRET` | JWT 签名密钥，建议 64 位随机串 | 进程级临时密钥 |
| `AUTH_TOKEN_TTL_HOURS` | Token 有效期 | `168` |
| `AUTH_ALLOW_REGISTER` | 是否开放自助注册 | `true` |
| `MAX_CONCURRENT_PER_USER` | 单用户并发任务上限 | `1` |
| `RAG_ENABLED` | 历史检索总开关 | `false` |
| `RAG_MILVUS_URI` | Milvus 地址 | `http://127.0.0.1:19530` |
| `RAG_EMBED_MODEL_PATH` | 本地 embedding 模型路径 | `D:/models/bge-m3` |
| `RAG_CACHE_ENABLED` / `RAG_CACHE_TTL` | 检索结果 Redis 缓存 | `true` / `600` |
| `RABBITMQ_HOST` / `RABBITMQ_PORT` / `RABBITMQ_USER` / `RABBITMQ_PASSWORD` | RabbitMQ 连接 | `127.0.0.1` / `5672` / `guest` |
| `TA_QUEUE_NAME` | 分析任务队列名 | `ta.analysis` |

> 辩论轮次还可在提交分析请求时通过 `invest_rounds` / `risk_rounds` 覆盖默认值。

## 🔌 API 一览

启动 API 后访问 `/docs` 查看交互式文档。

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/healthz` | 健康检查 |
| `GET` | `/api/status` | 系统状态（MCP / LLM / 轮次 / 会话数） |
| `GET` | `/api/rag/status` | RAG 状态（开关 / 模型 / 向量块数） |
| `POST` | `/api/analysis` | 提交分析任务，返回 `task_id` |
| `GET` | `/api/analysis/{task_id}` | 查询任务状态与进度 |
| `POST` | `/api/analysis/{task_id}/cancel` | 请求取消任务 |
| `GET` | `/api/tasks` | 任务列表 |
| `GET` | `/api/sessions` | 历史会话列表 |
| `GET` | `/api/sessions/{id}` | 会话详情 |
| `GET` | `/api/export/{id}?fmt=md\|pdf\|docx` | 导出报告 |
| `POST` | `/api/auth/register` | 用户注册 |
| `POST` | `/api/auth/login` | 登录并获取 JWT |
| `GET` | `/api/auth/me` | 当前用户信息 |
| `GET` | `/api/auth/config` | 认证配置（是否开放注册等） |

提交分析示例：

```bash
curl -X POST http://127.0.0.1:8000/api/analysis \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <token>" \
  -d '{"query": "分析苹果公司股票", "invest_rounds": 1, "risk_rounds": 1}'
```

## 🧪 测试

```bash
pytest -q src/tests
```

说明：

- 部分用例依赖本地服务（MySQL / Redis / RabbitMQ / Milvus），未启动时请按用例说明跳过。
- 部分用例读取 `data/dump/` 下的历史会话样本；该目录为运行时数据，不随仓库分发，需要自备样本。
- 黄金样本位于 [src/tests/golden/](src/tests/golden/)，用于校验领域行为与提示词输出。

## 🔒 安全须知

- **不要提交真实密钥**：`.env`、`mcp_config.json` 已被 [.gitignore](.gitignore) 排除，仓库只保留 `.example` 模板。
- **密钥泄露后及时轮换**：若密钥曾出现在示例文件、截图、提交历史中，请到服务商控制台吊销并重新生成。
- **生产部署**：设置强 `AUTH_SECRET`、保持 `AUTH_ENABLED=true`、收紧 [CORS 白名单](src/presentation/api/main.py)（当前开发默认 `*`），并在反向代理层启用 HTTPS。
- **数据库与队列**：不要使用默认口令（如 MySQL 弱密码、RabbitMQ `guest/guest`），并限制其监听地址。

## 🤝 贡献

欢迎提交 Issue 和 Pull Request。

## 📄 许可证

本项目基于 MIT 许可证，详见 [LICENSE](LICENSE)。

## 📬 联系方式

- 邮箱：`guangxiangdebizi@gmail.com`
- GitHub：[guangxiangdebizi](https://github.com/guangxiangdebizi)
- LinkedIn：[Xingyu Chen](https://www.linkedin.com/in/xingyu-chen-b5b3b0313/)
- Bilibili：[个人空间](https://space.bilibili.com/51239486)

---

**TradingAgents-MCPmode** —— 让 AI 智能体团队为你的投资决策保驾护航 🚀📈
