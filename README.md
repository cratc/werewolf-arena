# AI 狼人杀斗蛐蛐

纯 AI 玩家对局，人类以上帝视角观赛。当前是 [四周计划](PLAN.md) **第二阶段第 6 天**：九人标准局可通过 API 使用随机或模型决策跑完整局、保存到 SQLite，并按事件日志重演整局或任意非空前缀。网页可配置模型档案和座位绑定，观赛页仍只创建空对局。规则、术语和相关项目的核实状态见[资料库](docs/research/README.md)。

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
| `AI_BASE_URL` | `ai.base_url` | 空，兼容接口根地址（需要 `/v1` 时请包含在内） |
| `AI_API_KEY` | `ai.key` | 空，可选密钥 |
| `AI_MODEL` | `ai.model` | 空，模型名 |

启动时，若模型档案表为空且接口地址、模型名均非空，会导入一条名为 `default` 的档案，不自动绑定座位。有档案时不会覆盖或追加。若要永久删除最后一条档案，请同时清空上述导入配置，否则下次启动会再次导入。

**密钥明文保存在本机 SQLite 中**，包括从环境变量导入的密钥。接口仅返回掩码，编辑时留空或回传掩码会保留原密钥。配置接口没有登录鉴权，请仅在可信本机使用，妥善保管数据库和备份。`config.toml` 和默认数据库目录已加入 `.gitignore`。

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

## 模型对局

向 `POST /api/games` 发送 JSON `{"ai_mode":"model"}`，服务读取 1–9 号位的绑定快照并同步跑完。每个决策只向对应档案的 `POST {base_url}/chat/completions` 发送该玩家的规则、身份、可见历史与合法选项，使用档案的模型、认证、温度、令牌上限与超时。狼队仍由存活狼中座号最小者代表。

模型返回 `{"reasoning":"简短决策依据","action":{"type":"vote","target":3}}` 这样的 JSON。公开发言使用 `type="speech"`、`target=null`，另给出 50–200 字的 `speech`。技能用技能名，投票用 `vote`；动作与目标必须成对匹配。解析错误会带原文和错误说明重试，调用失败也重试，每次决策最多调用两次。未绑定或仍失败时用合法随机行动、模板发言。整局模型调用预算为 300 秒，耗尽或超过 20 轮后不再调用模型，以兜底方式完成对局。

创建和查询接口均返回**上帝视角**的 `events`，不能直接传给玩家。模型模式下，每次行动前有一条 `audience="referee"` 的 `decision`，其中 `payload` 记录座号、`reasoning`、`source` 和 `fallback`；兜底时 `reason` 说明原因（如 `unbound`）。公开发言保存在 `speech` 事件的 `payload.text`。回放使用已记录的选择，不再请求模型。

## 测试

```bash
.venv/bin/python -m pytest -q
.venv/bin/python scripts/autoplay.py -n 20
```

引擎测试覆盖技能边界、胜负、信息隔离、固定种子复现与整局事件落盘。模型测试模拟 HTTP 响应，覆盖视角提示词、解析、重试兜底和九座对局回放，不连接外部服务。接口测试用 FastAPI `TestClient` 和临时数据库，不监听端口。测试客户端使用定时唤醒以兼容限制线程通知的沙箱，不影响应用运行。

## 本地启动

仅在允许监听端口的主机终端运行：

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000/>。「观赛」页检查服务状态，点击「创建空对局」可保存一局并打开查询结果。「模型配置」页可增删改查档案，为 1–12 号座位分别选择档案或「未绑定」，选择后立即保存。只有点击「测试连通」才向相应服务发送 `GET {base_url}/models`，有密钥时使用 Bearer 认证。接口文档位于 `/docs`。

| 接口 | 行为 |
| --- | --- |
| `GET /health` | `200`，返回 `{"status":"ok"}` |
| `POST /api/games` | 无请求体时创建空局；传 `{"ai_mode":"random"}` 或 `{"ai_mode":"model"}` 同步跑完整局。`201` 返回对局，`Location` 响应头指向查询路径 |
| `GET /api/games/{id}` | `200` 返回已保存的对局，含 `events` 和 `result`（未结束为 `null`），不存在时返回 `404` |
| `GET /api/model-profiles`、`GET /api/model-profiles/{id}` | 查询档案列表或单条档案 |
| `POST /api/model-profiles` | `201` 新建，省略 ID 时自动生成，重复 ID 返回 `409` |
| `PUT /api/model-profiles/{id}`、`DELETE /api/model-profiles/{id}` | 更新档案，或删除并自动解绑相关座位 |
| `POST /api/model-profiles/{id}/test` | 按档案超时测试，最长 15 秒；返回延迟、模型总数和前 20 个模型 ID，失败时 `ok=false` 并附 `error` |
| `GET /api/seat-bindings`、`PUT /api/seat-bindings/{seat}` | 查询 12 个座位，或传 `{"profile_id":"档案 ID"}` 绑定单座；传 `{"profile_id":null}` 清除 |
| `GET /` | `200` 返回观赛与配置页 |

「空对局」指 `phase=waiting`、`round_no=0`、`players=[]`。`board` 保存 9 人标准局配置快照，不代表已经分配座位。创建时在同一事务中写入 `games` 和序号为 1 的 `game_created` 事件，不写入 `players`。事件按对局内的 `seq` 唯一排序，受众可为裁判、全体或指定座位。警长是附加职务，不占独立牌位。

## 目录

```text
app/
  main.py          FastAPI 应用工厂、路由和生命周期
  config.py        TOML 与环境变量读取
  engine/          九人规则引擎、决策接口、视角与事件模型
  ai/              模型档案、连通测试、视角提示词、结构化解析与模型决策
  db/              对局、事件与模型配置的 schema.sql 和 SQLite 读写
static/            原生观赛占位页与模型配置页
scripts/           随机跑局与事件校验
tests/             引擎、回放、档案与绑定测试，使用 TestClient 和模拟模型服务
docs/research/     规则、黑话、AI 项目笔记和来源索引
```

6/12 人板子、人格库、狼队夜聊和完整观赛界面不在当前交付范围。
