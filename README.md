> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 绿化断枝灾后补种目录

公共绿地苗源协调员提交灾后苗圃补种询单，服务返回按苗源和供货量组合的补苗报价。每条建议带有效版本、检索来源和观测状态。灾后补植排除异地检疫未通过的苗木批次。

## 本地运行

```sh
export PYTHONPATH=src
python3 -m nurseryrepair demo
python3 -m nurseryrepair demo --dirty
python3 -m unittest
pytest -q
```

`demo --dirty` 使用独立的临时库，先查询登记册，再签发含错误行的增量、变更限制与观测值，最后展示变化前后的结果与拒绝原因。

## 查询与发布

```sh
python3 -m nurseryrepair seed
python3 -m nurseryrepair nursery '补植行道树' --request-id local-example
python3 -m nurseryrepair versions
python3 -m nurseryrepair serve --seed
```

`--input` 可以读取由 `working_register.json` 的 `query` 对象另存的请求。`load` 接收登记、签发、恢复、词典、限制和观测 JSON。

## 实物批次报价（M8）

补苗询单还可以按苗圃实物批次报价：不同登记点并发补登同一批苗只算一份库存；批号对应关系补正后新报价按补正结果计算，旧报价永久保留签发时的批次依据；撤回对应关系后晚到的旧序号记录不能让关系复活；证据不全的存疑苗量由配苗检索按保守系数决定可报量。

```sh
PYTHONPATH=src python3 -m nurseryrepair batch-demo
PYTHONPATH=src python3 -m nurseryrepair --db /tmp/batch.sqlite3 load batch-registrations sample_data/batch_registrations.example.json
PYTHONPATH=src python3 -m nurseryrepair --db /tmp/batch.sqlite3 load batch-mappings sample_data/batch_mappings.example.json
PYTHONPATH=src python3 -m nurseryrepair --db /tmp/batch.sqlite3 batch-quote --input sample_data/batch_query.example.json
PYTHONPATH=src python3 -m nurseryrepair --db /tmp/batch.sqlite3 batch-receipt batch-example-001
```

`batch-demo` 使用 `sample_data/batch_register.json` 自动按顺序完成补登、并发去重、映射补正、旧回执回读、撤回与晚到记录拦截、证据分层配苗，并输出 21 项自检结果（`failed` 为 0 即全部不变量通过）。HTTP 对应入口为 `POST /api/nursery/batch-quote` 与 `GET /api/nursery/batch-receipt?request_id=…`；登记与映射写入走 `POST /api/admin/batch-registrations`、`POST /api/admin/batch-mappings`（操作员密钥）。字段与语义见 [接口与运行数据](docs/SPEC.md) 的“实物批次、批号对应与批次报价”一节。

## Compose

```sh
docker compose up --build -d
curl -fsS http://127.0.0.1:18218/healthz
curl -fsS http://127.0.0.1:18218/routes
docker compose exec app python3 -m nurseryrepair demo --dirty
docker compose exec app python3 -m unittest
docker compose down
```

使用 `POST /api/nursery` 提交查询，`GET /api/nursery/receipt?request_id=…` 回读判断，`POST /api/nursery/feedback` 记反馈。变更接口需要 `SEARCH_OPERATOR_KEY`。通过 `SEARCH_READER_KEYS` 配置可读取授权条目的身份。两项均由环境注入。查询与管理的字段字典见 [接口与运行数据](docs/SPEC.md)。
