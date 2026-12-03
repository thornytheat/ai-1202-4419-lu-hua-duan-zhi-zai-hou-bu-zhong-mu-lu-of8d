"""实物批次的证据分层配苗裁决。

苗圃登记上来的同一实物批次只有一份库存。批次内被证据覆盖的株数是
``certain``（硬库存），证据没齐的部分是 ``doubtful``（存疑库存）。
全扣会耽误补种，全报又可能报足后无苗可发，因此本模块（配苗检索的业务裁决
层）按保守证据系数决定每个存疑批次允许报价的数量，再在询单量与展示行数内
做确定性分配。任何报价行都不会超过该批次的实物一份量。
"""

from dataclasses import dataclass, field


EVIDENCE_COMPLETE = 'complete'
EVIDENCE_PARTIAL = 'partial'
EVIDENCE_MISSING = 'missing'

RULE_ID = 'evidence_tier_conservative_v1'

COVERED = 'batch_quote_covered'
PARTIAL = 'partial_batch_supply'
NO_BATCH = 'no_physical_batch'

REASON_VERIFIED = 'batch_evidence_verified'
REASON_PARTIAL = 'batch_evidence_partial_quota'
REASON_MISSING = 'batch_evidence_conservative_quota'


@dataclass(frozen=True)
class BatchSupply:
    """配苗裁决看到的一个实物批次（已完成并发补登去重）。"""

    batch_id: str
    quantity: int
    verified: int
    doubtful: int
    points: int = 1
    nursery: str | None = None
    codes: tuple[str, ...] = ()
    evidence_state: str = EVIDENCE_PARTIAL

    @classmethod
    def from_view(cls, view):
        return cls(batch_id=view.batch_id, quantity=view.quantity, verified=view.verified_quantity,
                   doubtful=view.doubtful_quantity, points=len(view.points) or 1, nursery=view.nursery,
                   codes=tuple(view.codes),
                   evidence_state=classify_evidence(view.verified_quantity, view.quantity))


def classify_evidence(verified, quantity):
    if quantity <= 0 or verified >= quantity:
        return EVIDENCE_COMPLETE
    if verified <= 0:
        return EVIDENCE_MISSING
    return EVIDENCE_PARTIAL


def evidence_factor(batch, settings):
    """存疑部分可报价比例：基线保守系数 + 多个独立登记点相互印证的加成。

    系数始终落在 ``[0, max_ratio]``；没有任何证据覆盖的批次也保留一个正的
    保守报价额度，避免“存疑苗全扣”耽误补种，但绝不会按存疑全量报价。
    """
    settings = settings or {}
    base = float(settings.get('batch_doubtful_ratio', 0.5))
    boost = float(settings.get('batch_corroboration_boost', 0.1)) * max(0, batch.points - 1)
    maximum = float(settings.get('batch_doubtful_max_ratio', 0.9))
    return min(maximum, max(0.0, base + boost))


def batch_risk_decision(batch, settings):
    # 证据状态以数量口径为准（verified/quantity），不依赖调用方传入的标签。
    state = classify_evidence(batch.verified, batch.quantity)
    if batch.doubtful <= 0 or state == EVIDENCE_COMPLETE:
        factor = 1.0
        doubtful_quotable = 0
        reason = REASON_VERIFIED
    else:
        factor = evidence_factor(batch, settings)
        # 向下取整：保守侧宁可少报一株，也不把存疑量放大成可发承诺。
        doubtful_quotable = int(batch.doubtful * factor + 1e-9)
        reason = REASON_MISSING if state == EVIDENCE_MISSING else REASON_PARTIAL
    cap = batch.verified + doubtful_quotable
    return {
        'batch_id': batch.batch_id,
        'nursery': batch.nursery,
        'evidence_state': state,
        'physical_quantity': batch.quantity,
        'verified_quantity': batch.verified,
        'doubtful_quantity': batch.doubtful,
        'corroborating_points': batch.points,
        'doubtful_quote_factor': round(factor, 6),
        'doubtful_quotable': doubtful_quotable,
        'doubtful_withheld': batch.doubtful - doubtful_quotable,
        'quotable_cap': cap,
        'decision_reason': reason,
    }


@dataclass(frozen=True)
class BatchOfferLine:
    batch_id: str
    quantity: int
    certain: int
    doubtful: int
    cap: int
    reason: str
    evidence_state: str
    nursery: str | None = None
    codes: tuple[str, ...] = ()

    def describe(self):
        return {'identifier': self.batch_id, 'title': f'实物批次 {self.batch_id}', 'batch_id': self.batch_id,
                'nursery': self.nursery, 'source': self.codes[0] if self.codes else self.batch_id,
                'batch_codes': list(self.codes), 'quantity': self.quantity, 'certain_quantity': self.certain,
                'doubtful_quantity': self.doubtful, 'quotable_cap': self.cap, 'evidence_state': self.evidence_state,
                'reason': self.reason}


@dataclass(frozen=True)
class BatchOfferDecision:
    lines: tuple[BatchOfferLine, ...] = ()
    status: str = NO_BATCH
    total_quoted: int = 0
    open_quantity: int = 0
    evidence_decisions: tuple[dict, ...] = ()
    reasons: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    def describe(self):
        return {'status': self.status, 'items': [line.describe() for line in self.lines],
                'total_quoted': self.total_quoted, 'open_quantity': self.open_quantity,
                'evidence_decisions': list(self.evidence_decisions), 'reason_counts': self.reasons,
                **self.details}


def _priority(batch, risk):
    rank = {EVIDENCE_COMPLETE: 0, EVIDENCE_PARTIAL: 1, EVIDENCE_MISSING: 2}
    share = batch.verified / batch.quantity if batch.quantity else 0.0
    return (rank.get(risk['evidence_state'], 3), -share, -risk['verified_quantity'],
            -risk['quotable_cap'], batch.batch_id)


def decide_batch_offers(batches, amount, limit, settings):
    """按证据优先级把询单量分配到实物批次的保守可报上限内。

    分配确定性：证据越齐、硬库存占比越高的批次先报；同键按批次标识稳定打破。
    每个批次行先吃证据确认量，再吃配苗裁决允许的存疑额度。
    """
    amount = int(amount)
    limit = int(limit)
    batches = tuple(batches)
    if not batches:
        return BatchOfferDecision(reasons={'no_physical_batch': 1}, status=NO_BATCH,
                                  open_quantity=amount,
                                  details={'allocation_rule': RULE_ID, 'demand_amount': amount})
    risks = {batch.batch_id: batch_risk_decision(batch, settings) for batch in batches}
    ordered = sorted(batches, key=lambda batch: _priority(batch, risks[batch.batch_id]))
    remaining = amount
    lines = []
    for batch in ordered:
        if remaining <= 0 or len(lines) >= limit:
            break
        risk = risks[batch.batch_id]
        allocated = min(remaining, risk['quotable_cap'])
        if allocated <= 0:
            continue
        certain = min(allocated, batch.verified)
        doubtful = allocated - certain
        lines.append(BatchOfferLine(batch.batch_id, allocated, certain, doubtful, risk['quotable_cap'],
                                    risk['decision_reason'], risk['evidence_state'], batch.nursery,
                                    tuple(batch.codes)))
        remaining -= allocated
    total = amount - remaining
    status = COVERED if remaining == 0 else PARTIAL
    for line in lines:
        risks[line.batch_id]['allocated_quantity'] = line.quantity
    for risk in risks.values():
        risk.setdefault('allocated_quantity', 0)
    details = {
        'allocation_rule': RULE_ID,
        'demand_amount': amount,
        'line_limit': limit,
        'physical_total': sum(b.quantity for b in batches),
        'verified_total': sum(b.verified for b in batches),
        'doubtful_total': sum(b.doubtful for b in batches),
        'doubtful_quotable_total': sum(r['doubtful_quotable'] for r in risks.values()),
        'doubtful_withheld_total': sum(r['doubtful_withheld'] for r in risks.values()),
        'distinct_batches': len(batches),
    }
    return BatchOfferDecision(tuple(lines), status, total, remaining,
                              tuple(risks[batch.batch_id] for batch in ordered),
                              {'batch_evidence_partial': sum(1 for r in risks.values()
                                                             if r['evidence_state'] != EVIDENCE_COMPLETE)},
                              details)


# 命名别名：部分实现/测试按“计划批次报价”的习惯命名该裁决入口。
plan_batch_offers = decide_batch_offers
