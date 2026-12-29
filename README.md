# AI 狼人杀斗蛐蛐

纯 AI 玩家对局，人类以上帝视角观赛。当前是 [四周计划](PLAN.md) **第一阶段第 1 天**：可创建、保存、查询空对局。没有发牌、回合推进、胜负判定或模型调用。规则、术语和相关项目的核实状态见[资料库](docs/research/README.md)。

## 安装

需要 Python 3.11+，并带有支持 JSON 函数的 SQLite（建议 3.38+）。在项目根目录执行：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

前端是原生 HTML/CSS/JS，无须 Node.js 或构建步骤。创建和查询对局不需要任何 AI 凭据。

## 配置（可选）

默认直接运行。如需本地配置，可把 `config.example.toml` 复制为 `config.toml`。优先级为**环境变量 > 根目录的 `config.toml` > 默认值**。相对数据库路径从项目根目录解析。

| 环境变量 | TOML 字段 | 默认值与用途 |
| --- | --- | --- |
| `WEREWOLF_DB_PATH` | `db_path` | `data/werewolf.sqlite3`，应用启动时创建目录和表 |
| `AI_BASE_URL` | `ai.base_url` | 空，预留兼容接口地址 |
| `AI_API_KEY` | `ai.key` | 空，预留密钥，建议仅通过环境变量提供 |
| `AI_MODEL` | `ai.model` | 空，预留模型名 |

`config.toml` 和默认数据库目录已加入 `.gitignore`。不要把真实密钥写进示例文件、源码或对局日志。

## 冒烟测试

```bash
python -m unittest discover -s tests -v
```

测试用 FastAPI `TestClient` 在进程内发请求，不监听端口。每项使用独立临时数据库，覆盖健康检查、空对局和首条事件落盘、重建应用后查回原局、未知对局 404、首页与静态资源。测试客户端使用定时唤醒以兼容限制线程通知的沙箱，不影响应用运行。

## 本地启动

仅在允许监听端口的主机终端运行：

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000/>。占位页会检查服务状态，点击「创建空对局」可保存一局并打开查询结果。接口文档位于 `/docs`。

| 接口 | 行为 |
| --- | --- |
| `GET /health` | `200`，返回 `{"status":"ok"}` |
| `POST /api/games` | 无须请求体；`201` 返回对局，`Location` 响应头指向查询路径 |
| `GET /api/games/{id}` | `200` 返回已保存的对局，不存在时返回 `404` |
| `GET /` | `200` 返回观赛占位页 |

「空对局」指 `phase=waiting`、`round_no=0`、`players=[]`。`board` 保存 9 人标准局配置快照，不代表已经分配座位。创建时在同一事务中写入 `games` 和序号为 1 的 `game_created` 事件，不写入 `players`。事件按对局内的 `seq` 唯一排序，受众可为裁判、全体或指定座位。警长是附加职务，不占独立牌位。

## 目录

```text
app/
  main.py          FastAPI 应用工厂、路由和生命周期
  config.py        TOML 与环境变量读取
  engine/          阶段、角色、板子、事件载荷与规则引擎协议
  ai/              模型配置占位，不依赖规则引擎
  db/              三张表的 schema.sql 和 SQLite 读写
static/            原生观赛占位页
tests/             TestClient 冒烟测试
docs/research/     规则、黑话、AI 项目笔记和来源索引
```

下一步按计划只推进第 2 天的 9 人标准局状态机。6/12 人板子、AI 接入和完整观赛界面均不在当前交付范围。
