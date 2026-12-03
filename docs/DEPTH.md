# 绿化断枝灾后补种目录的数据处理

- 领域 AI/ML / 搜索与推荐

## 功能模块

| 模块 | 操作 | 对外入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| M1 词典与上下文 | 输入“补植行道树”，查找当前有效叫法“绿化补种”并保留位置。 | lexicon | `src/nurseryrepair/planting_intent/contracts.py` `src/nurseryrepair/planting_intent/phrases.py` `src/nurseryrepair/planting_intent/service.py` | `tests/test_planting_intent.py` |
| M2 目录增量与签发 | 苗圃发运核对员隔离坏行，签发或恢复灾后苗圃补种询单相关名册。 | stage、publish、restore | `src/nurseryrepair/nursery_inbound/contracts.py` `src/nurseryrepair/nursery_inbound/changes.py` `src/nurseryrepair/nursery_inbound/service.py` | `tests/test_nursery_inbound.py` |
| M3 准入和限制 | 灾后补植排除异地检疫未通过的苗木批次。窗口与限制版本按请求时刻读取。 | restrictions | `src/nurseryrepair/site_suitability/contracts.py` `src/nurseryrepair/site_suitability/eligibility.py` `src/nurseryrepair/site_suitability/service.py` | `tests/test_site_suitability.py` |
| M4 候选发现 | 在可见条目上构建倒排表，结合当前业务的第二个候选来源。 | nursery | `src/nurseryrepair/sapling_lookup/contracts.py` `src/nurseryrepair/sapling_lookup/matching.py` `src/nurseryrepair/sapling_lookup/service.py` | `tests/test_sapling_lookup.py` |
| M5 特征兼容 | 按采样和到达双时点读取可供株数，并提供明确的目录兜底。 | observations | `src/nurseryrepair/stock_maturities/contracts.py` `src/nurseryrepair/stock_maturities/history.py` `src/nurseryrepair/stock_maturities/service.py` | `tests/test_stock_maturities.py` |
| M6 业务裁决 | 按照目录、匹配证据和实测信号编排按苗源和供货量组合的补苗报价。 | nursery | `src/nurseryrepair/coverage_planning/contracts.py` `src/nurseryrepair/coverage_planning/selection.py` `src/nurseryrepair/coverage_planning/service.py` | `tests/test_coverage_planning.py` |
| M7 签发和回读 | 生成按苗源和供货量组合的补苗报价的可追溯摘要，根据实时生效版本校验反馈与回读。 | receipt、feedback | `src/nurseryrepair/sourcing_list/contracts.py` `src/nurseryrepair/sourcing_list/audit.py` `src/nurseryrepair/sourcing_list/service.py` | `tests/test_sourcing_list.py` |
| M8 实物批次与批号对应 | 按苗圃实物批次给报价；并发补登同一批只算一份；批号对应补正/撤回带游标墓碑；证据不全的存疑量交配苗裁决给保守可报量；旧批次报价冻结签发依据。 | batch-quote、batch-receipt、batch-registrations、batch-mappings | `src/nurseryrepair/batch_registry/contracts.py` `src/nurseryrepair/batch_registry/inventory.py` `src/nurseryrepair/batch_registry/mapping.py` `src/nurseryrepair/coverage_planning/batch_allocation.py` `src/nurseryrepair/batch_registry/service.py` `src/nurseryrepair/batch_registry/receipts.py` | `tests/test_batch_physical_quotes.py` `tests/test_batch_entry.py` |

## 边界与回归验证

| 编号 | 场景 | 常见错误 | 处理方式 | 实现 | 用例 |
|---|---|---|---|---|---|
| TRAP-19 | 同一短语有多个词条 | 解析顺序左右最终词 | 显式优先级和稳定平局规则 | `src/nurseryrepair/planting_intent/service.py` | `tests/test_planting_intent.py::TestGlossary::test_competing_rules_have_deterministic_priority` |
| TRAP-23 | 相邻窗口共用边界 | 边界时刻重复放行 | 按半开区间读取有效窗口 | `src/nurseryrepair/site_suitability/eligibility.py` | `tests/test_site_suitability.py::TestEligibility::test_adjacent_windows_are_half_open` |
| TRAP-26 | 两位审核员准备同一版增量 | 迟到签发覆盖新目录 | 发布时比较目录世代 | `src/nurseryrepair/nursery_inbound/service.py` | `tests/test_nursery_inbound.py::TestEdition::test_concurrent_review_cannot_overwrite_newer_generation` |
| TRAP-35 | 准入条件过滤全部候选 | 空候选仍计算相关性或回退旧结果 | 掩码后无结果直接返回原因 | `src/nurseryrepair/sapling_lookup/service.py` | `tests/test_service_entry.py::TestBusinessEntry::test_rollback_must_not_resurrect_suspended_result` |
| TRAP-42 | 特征已采集但请求时尚未交付 | 事后看到的读数改变历史顺序 | 同时检查采样与接收时刻 | `src/nurseryrepair/stock_maturities/history.py` | `tests/test_stock_maturities.py::TestSignal::test_future_and_late_arrival_never_enter_early_decision` |
| TRAP-43 | 可见目录为空或没有相关条目 | 空集上错误打分 | 为全过滤与无召回分别编码 | `src/nurseryrepair/sapling_lookup/service.py` | `tests/test_sapling_lookup.py::TestRecall::test_empty_corpus_and_zero_relevant_terms_are_distinct` |
| TRAP-45 | 混用全角标识、组合重音与符号 | 替换时偏移落在相邻词 | 每个词保留原文位置范围 | `src/nurseryrepair/planting_intent/phrases.py` | `tests/test_planting_intent.py::TestGlossary::test_original_offsets_with_fullwidth_and_combining_mark` |
| TRAP-50 | 两个通道原始分数尺度不同 | 原始分值较大的路线盖过其他候选 | 按名次融合并用固定输入对账 | `src/nurseryrepair/sapling_lookup/matching.py` | `tests/test_sapling_lookup.py::TestRecall::test_reciprocal_rank_resists_raw_score_scale` |
| TRAP-53 | 无关的长查询和当前请求混跑 | 跨请求状态影响当前分数 | 每个查询用自己的词集合与上下文 | `src/nurseryrepair/sapling_lookup/service.py` | `tests/test_sapling_lookup.py::TestRecall::test_prior_query_does_not_change_scores_for_current_request` |
| TRAP-54 | 更新词典、目录或权限后继续使用旧回执 | 新版本仍返回旧候选或旧证据 | 为索引键和回执绑定上游版本 | `src/nurseryrepair/sourcing_list/audit.py` | `tests/test_sourcing_list.py::TestReceipt::test_stale_receipt_rejected_even_on_repeat` |
| TRAP-55 | 不同登记点并发补登同一实物批次 | 按补登条数把同一批库存累加两遍 | 登记按 registration_id 幂等，聚合按 physical_batch 去重取权威一份，写事务串行 | `src/nurseryrepair/batch_registry/inventory.py` | `tests/test_batch_physical_quotes.py::TestConcurrentRegistrationDedup::test_concurrent_points_register_same_physical_batch_once` |
| TRAP-56 | 补正批号对应关系后新旧报价口径不同 | 新报价仍用旧关系，或旧回执被新关系改写 | 映射走序号版本流，新报价按当时版本解析；批次回执自包含签发快照，回读不复核现行关系 | `src/nurseryrepair/batch_registry/mapping.py` `src/nurseryrepair/batch_registry/receipts.py` | `tests/test_batch_physical_quotes.py::TestMappingCorrectionAndReceiptBasis::test_correction_redirects_new_quote_but_old_receipt_freezes_basis` |
| TRAP-57 | 撤回对应关系后晚到的旧记录重放 | 旧序号 upsert 让墓碑后的关系重新生效 | 按批号维护单调游标与撤回墓碑，低序号/同序号异内容一律 stale_row_sequence | `src/nurseryrepair/batch_registry/mapping.py` | `tests/test_batch_physical_quotes.py::TestWithdrawalAndLateRecords::test_withdrawn_mapping_tombstone_blocks_late_legacy_record` |
| TRAP-58 | 证据没齐时全扣或全报 | 存疑苗全扣耽误补种，全报又可能报足无苗 | 配苗裁决按证据系数只给存疑量的保守额度并在需求/行数内确定性分配，行量不超实物一份 | `src/nurseryrepair/coverage_planning/batch_allocation.py` | `tests/test_batch_physical_quotes.py::TestEvidenceAllocationDecision::test_partial_evidence_planner_sets_conservative_doubtful_quota` `tests/test_batch_entry.py::TestBatchEntry::test_desk_quote_dedup_and_evidence_decision` |
| TRAP-59 | 批次报价的同号重试与跨读者回读 | 并发各写一份回执或跨主体读到他人报价 | (principal, request_id) 主键复用快照，同号异参 request_conflict，跨读者 batch_receipt_missing | `src/nurseryrepair/batch_registry/receipts.py` `src/nurseryrepair/batch_registry/service.py` | `tests/test_batch_physical_quotes.py::TestMappingCorrectionAndReceiptBasis::test_retry_same_request_returns_single_receipt_and_conflict_on_params` |

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。批次去重数量与证据分层额度以响应中的 `evidence_decisions`、`batch_sources` 复核；`python -m nurseryrepair batch-demo` 的 21 项自检全绿为端到端回归。
