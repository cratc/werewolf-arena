# AI 狼人杀斗蛐蛐

纯 AI 玩家对局，人类以上帝视角观赛。当前是 [四周计划](PLAN.md) **第一阶段第 3 天**：九人标准局可用随机决策跑完整局、保存到 SQLite，并按事件日志重演整局或任意非空前缀。现有 Web 接口仍只创建空对局，未接模型。规则、术语和相关项目的核实状态见[资料库](docs/research/README.md)。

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

## 九人标准局

```bash
python scripts/autoplay.py                       # 默认检查 20 局，不写数据库
python scripts/autoplay.py --games 1 --seed 42   # 复现指定局
```

狼队由存活狼中座号最小者代表，允许空刀、自刀。女巫默认仅首夜可自救，每晚最多用一瓶药，解药用完不再获知刀口。刀毒同中只死一次且不能开枪。夜间死讯不公开死因；发言按座号递增，投票全部完成后公开票型，平票或全弃票无人出局。死亡技能处理后判胜。屠边和屠城下，双方同时达成条件默认和局（`simultaneous_win="draw"`），可改为好人胜（`"good"`）或狼人胜（`"wolves"`）。

```python
from app.config import load_settings
from app.db.games import GameStore
from app.engine.decision import RandomDecision
from app.engine.game import GameEngine
from app.engine.replay import replay

engine = GameEngine(seed=42)
result = engine.run(RandomDecision(seed=42))
events = engine.god_view().events
verified = replay(events)
first_night = replay(events[:12])
store = GameStore(load_settings().db_path)
store.initialize()
saved = store.save_game(engine)
```

也可先调用 `engine.advance()` 发牌，再按 `engine.request` 中的玩家视角和合法选项调用 `engine.advance(action)`。发言允许替换占位文本。`player_view(座号)` 只提供公开与本人可见信息，`god_view()` 含完整事件，不能传给玩家。

发牌和随机决策分别设种子。固定发牌种子时，局 ID 由种子生成，事件时间为从 Unix 纪元起按序递增的逻辑时间，以便逐条比较。要在同一数据库多次保存同种子对局，构造时传不同的 `game_id`（例如 `uuid4()`）。不指定发牌种子则使用随机局 ID 和实际 UTC 时间。指定 `fixed_roles={座号: Role, ...}` 时不洗牌，须提供 1–9 号全部座位且角色数量与板子一致。

`replay(events)` 不依赖种子或数据库。它按开局配置、发牌和玩家行动重跑引擎，逐条校验序号、轮次、阶段、受众和内容；不一致时抛出带 `seq` 的 `ValueError`。返回的 `GodView` 沿用首事件的局 ID 和各事件原时间戳，未到 `GameEnded` 时 `result` 为 `None`。回放验证的是规则和日志的一致性，无法识别改写后仍自洽的输入，例如单独替换一段合法发言。

## 测试

```bash
python -m unittest discover -s tests -v
# 安装 pytest 后也可运行：python -m pytest -q
```

引擎测试覆盖技能边界、胜负、信息隔离、固定种子复现与整局事件落盘。冒烟测试用 FastAPI `TestClient` 在进程内发请求，不监听端口。每项使用独立临时数据库，覆盖健康检查、空对局和首条事件落盘、重建应用后查回原局、未知对局 404、首页与静态资源。测试客户端使用定时唤醒以兼容限制线程通知的沙箱，不影响应用运行。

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
  engine/          九人规则引擎、决策接口、视角与事件模型
  ai/              模型配置占位，不依赖规则引擎
  db/              三张表的 schema.sql 和 SQLite 读写
static/            原生观赛占位页
scripts/           随机跑局与事件校验
tests/             引擎规则测试与 TestClient 冒烟测试
docs/research/     规则、黑话、AI 项目笔记和来源索引
```

6/12 人板子、AI 接入和完整观赛界面均不在当前交付范围。
