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

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。
