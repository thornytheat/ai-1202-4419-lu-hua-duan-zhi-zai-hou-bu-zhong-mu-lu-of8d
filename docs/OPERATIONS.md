# 值班操作

苗圃发运核对员可在终端用 `PYTHONPATH=src python3 -m nurseryrepair demo --dirty` 复核登记册变更。

1. 查看 `initial` 下的业务结果及其版本。`changes.feed.rejected` 列出应退回的数据行。
2. 使用 `current.binding` 核对新目录、词典、限制和观测世代。`signals.reason` 告知某个建议所用的兜底来源。
3. 使用新的请求编号重试被版本变化拦下的回读。若需要恢复目录内容，先通过 `versions` 取当前世代，再用 `load restore` 提交恢复请求。

`sample_data/working_register.json` 是值班开始时的登记。`sample_data/operational_changes.json` 给出来源重发、冲突条目、过期时段及迟到的观测。运行目录 `state/` 存放 SQLite 持久化数据。启用多进程查询时只共享数据库卷，避免运行中复制 WAL 文件。

## 实物批次值班（M8）

批次台账与批号对应关系是独立流：补登走 `POST /api/admin/batch-registrations`（或 `load batch-registrations`），对应关系补正/撤回走 `POST /api/admin/batch-mappings`（或 `load batch-mappings`）。核对员可随时运行 `PYTHONPATH=src python3 -m nurseryrepair batch-demo`，它用 `sample_data/batch_register.json` 在临时库中复现并发补登去重、补正、旧回执冻结、撤回拦截晚到旧记录与证据分层配苗，末尾 21 项自检必须全部 `passed`、`failed` 为 0。

处置要点：

1. 同一实物批次被多个登记点补登是正常现象，报价按 `physical_batch` 去重后只算一份；若补登行被退回，查看 `rejected[].reason`（`conflicting_registration`、`invalid_integer` 等）。
2. 批号对应补正用更高 `sequence` 的 `upsert`；新报价立即按新关系解析，旧批次报价用 `GET /api/nursery/batch-receipt` 回读，看到的是签发时 `basis.mappings_as_of_issue`，不会被后续补正或撤回改写。
3. 撤回对应关系用更高 `sequence` 的 `withdraw`；撤回后到达的低序号旧变更会以 `stale_row_sequence` 退回，不要用重发旧序号的方式“恢复”关系——需要重新建立对应时提交更高序号的新 `upsert`。
4. 证据不全批次的可报量由配苗裁决按 `batch_doubtful_ratio` 等策略参数保守决定；`evidence_decisions[].doubtful_quotable` 是系统允许报出的存疑上限，`doubtful_withheld` 是主动扣下的量，调整策略需同步更新 `configs/policy.json`。
