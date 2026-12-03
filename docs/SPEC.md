# 绿化断枝灾后补种目录接口约定

## 查询

请求使用 JSON 对象。`request_id` 在同一读者下唯一，完全相同的重试读取已签发回执。`subject` 关联同一次业务，`text` 是原始查询。`district`、`category` 可限制地区与育苗方式，`units` 描述请求规格。`amount` 与 `limit` 为正整数。`from_request` 关联本读者同一业务的前序回执。

`at` 是 UTC Unix 秒，可省略。目录、词典和观测取当时版本。历史请求仍需通过现在的授权和禁令。目录条目、关闭令和有效期均使用 `[opens, closes)`。

## 目录与限制

一个目录条目由 `identifier`、`title`、`detail`、`source`、`district`、`category`、`tags`、`audience`、`opens`、`closes`、`capacity`、`units`、`quality`、`fallback`、`flags` 和 `partner` 给出。`sequence` 为来源端单调游标，`upsert` 替换条目，`withdraw` 保留游标并移出当前目录。`fallback` 的单位为 unit，在没有可用观测时使用。灾后补植排除异地检疫未通过的苗木批次。

`POST /api/admin/stage` 使用 `draft, expected_generation, changes` 准备增量，`publish` 使用 `draft, effective_at` 签发，`restore` 使用 `target_generation, expected_generation, effective_at` 恢复旧内容并保留当前游标。相同编号和版本的相同操作可重试，提交到旧世代会得到 409。`restrictions` 用 `rules` 全量替换现行限制，包含 `kind, selector, subject, opens, closes, reason`。授权的 `subject` 为 `principal:role`，角色须出现在条目 `audience`。

## 检索与在线特征

主通道采用TF-IDF 余弦，只统计可见且通过准入的目录。第二候选来源为 `title_neighborhood`。系统以 `weight / (rrf_floor + rank)` 合并两个通道，原始分数不跨通道直接比较。名次和平分按标识稳定打破。

`observations` 用 `rows` 追加 `available`，包含 `identifier, field, sampled, received, schema, unit, value, origin`。`lexicon` 用 `entries` 提交 `source, target, priority, scope`。两者均带 `expected_generation` 与 `effective_at`。第 2 版使用 unit，第 1 版的 tray 按 `legacy_factor` 转换。采样与交付两时刻都不晚于查询时才可用，并受 `feature_ttl` 约束。选择最近截面中的保守分位点，不将单个延迟事件重复计入。

## 签发与反馈

`planting_sources` 是最终列表，`selection` 是给公共绿地苗源协调员的业务摘要。`rejected` 给出过滤原因汇总，未授权条目不参与候选统计。`binding` 记录目录、词典、限制和观测版本。上游换版后旧回执返回 `edition_changed`，客户端以新请求编号重新查询。反馈字段为 `request_id, action_id, kind, item_id, note`，同一 `action_id` 可安全重试。

## 实物批次、批号对应与批次报价（M8）

补苗询单在苗源检索之外，还按**苗圃实物批次**给出可供报价。实物批次是唯一库存实体；登记点（`point`，如“登记点1”）提交的补登记录用 `registration_id` 幂等，不同登记点的不同记录可以指向同一 `physical_batch`，聚合时该批次只保留一份库存（权威数量取来源游标最新的补登，重复补登计入 `duplicate_reports`，绝不按条数累加）。补登文档为 `{expected_generation?, effective_at?, rows[]}`，行字段 `registration_id, point, batch_code, quantity, verified_quantity?, physical_batch?, nursery?, evidence_complete?, evidence[], sequence?, received?, sampled?`；坏行以 `{row, reason}` 隔离，同号异内容判 `conflicting_registration`。

批号对应关系是 `batch_code → physical_batch` 的游标状态流 `batch_mappings`，变更文档为 `{expected_generation, effective_at, changes[]}`，行操作 `upsert`（建立/补正，必须给 `physical_batch`）与 `withdraw`（撤回留墓碑），每行带单调 `sequence`。同批号序号低于当前游标的旧记录（含撤回后晚到的旧 upsert）判 `stale_row_sequence`，不能让已撤回关系重新生效；同序号同内容重放幂等，同序号异内容判冲突。版本按 `issued<=at` 半开读取；撤回后该批号不再解析到实物批次，引用它的晚到补登作为事实留存但进入 `unresolved_registrations`。

`POST /api/nursery/batch-quote`（CLI：`python -m nurseryrepair batch-quote --input …`）接收与主询单同构的 `request_id, subject, text, at, amount, limit, district, category, units, batch_id?, batch_code?`，返回 `kind=batch_quote` 的回执：`batch_sources` 每行是一个实物批次（`identifier=batch_id`，含 `quantity, certain_quantity, doubtful_quantity, quotable_cap, evidence_state, reason, batch_codes, points`），`evidence_decisions` 给出每个批次的证据分层裁决。证据没齐的批次中，`verified_quantity` 为硬库存全额可报；存疑量按 `batch_doubtful_ratio`（默认 0.5）加 `batch_corroboration_boost`（每个额外独立登记点 +0.1，上限 `batch_doubtful_max_ratio` 默认 0.9）向下取整得到 `doubtful_quotable`，配苗裁决（`coverage_planning.batch_allocation.decide_batch_offers`）再按证据优先顺序在 `amount` 与 `limit` 内确定性分配，报价永不超过实物一份量与 `amount`。状态为 `batch_quote_covered` / `partial_batch_supply` / `no_physical_batch`。

批次回执表 `batch_quote_receipts` 按 `(principal, request_id)` 保存**自包含签发快照** `basis`（含签发时的 `batch_mappings` 世代、逐条对应关系、批次身份与设置指纹）。`GET /api/nursery/batch-receipt?request_id=…`（CLI：`batch-receipt`）始终回读该快照：批号对应补正或撤回只影响之后的新报价，旧报价仍可查到签发时的批次依据，不返回 `edition_changed`。相同 `request_id` 与相同参数重试返回同一份回执；同号异参返回 `request_conflict`。

管理入口与既有变更接口同构：`POST /api/admin/batch-registrations` 与 `POST /api/admin/batch-mappings`（需要操作员密钥），CLI 为 `python -m nurseryrepair load batch-registrations|batch-mappings <file>`（下划线写法 `batch_registrations`/`batch_mappings` 同义）。`python -m nurseryrepair batch-demo` 用 `sample_data/batch_register.json` 走查并发去重、补正、旧回执冻结、撤回拦截晚到记录与证据分层分配，并自检全部不变量。

