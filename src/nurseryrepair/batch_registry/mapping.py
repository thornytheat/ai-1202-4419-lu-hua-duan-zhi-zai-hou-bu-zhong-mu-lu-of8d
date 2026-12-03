"""批号对应关系的补正与撤回。

对应关系是一条按批号（``batch_code``）维护的来源端游标状态：

* ``upsert`` + 更高 ``sequence`` 建立或补正（改指正确的实物批次）；
* ``withdraw`` + 更高 ``sequence`` 留下撤回墓碑并保留游标；
* 序号不高于当前游标的旧记录（包括撤回之后才晚到的旧 upsert）一律
  ``stale_row_sequence`` 拒绝，不能让已撤回的关系重新生效；
* 同序号同内容的重放幂等，同序号异内容判冲突。

状态整体写入 ``batch_mappings`` 版本流，查询按 ``[opens, closes)`` 同款的
``issued<=at`` 取当时版本，旧报价回执则自带签发时快照，不依赖这里的现行状态。
"""

from ..storage import Problem, many, whole
from .contracts import MAPPING_STREAM, OP_UPSERT, OP_WITHDRAW, MappingChange


def consolidate_mappings(previous, changes, effective_at):
    """把一批变更合并进上一版状态，返回 ``(merged, applied, rejected, replayed)``。"""
    merged = {code: dict(state) for code, state in (previous or {}).items()}
    rejected = []
    applied = []
    replayed = 0

    # 同一批内同批号同序号的多条记录先做冲突检测（与目录增量一致）。
    by_code = {}
    parsed = []
    for row, raw in enumerate(many(changes, 'changes'), start=1):
        try:
            change = MappingChange.read(raw, row)
        except Problem as error:
            rejected.append({'row': row, 'reason': error.code})
            continue
        parsed.append(change)
        by_code.setdefault(change.batch_code, []).append(change)

    for code, code_changes in sorted(by_code.items()):
        top_sequence = max(change.sequence for change in code_changes)
        top = [change for change in code_changes if change.sequence == top_sequence]
        distinct = {(_state_signature(change)) for change in top}
        if len(top) > 1 and len(distinct) > 1:
            for change in top:
                rejected.append({'row': change.row, 'reason': 'conflicting_mapping'})
            # 冲突的最高序号整组不应用；更低序号仍按旧游标规则处理。
            candidates = [c for c in code_changes if c.sequence < top_sequence]
        else:
            candidates = code_changes
        for change in sorted(candidates, key=lambda c: (c.sequence, c.row)):
            current = merged.get(code)
            if current is not None and change.sequence < current['sequence']:
                rejected.append({'row': change.row, 'reason': 'stale_row_sequence'})
                continue
            if current is not None and change.sequence == current['sequence']:
                if _same_state(current, change, effective_at):
                    replayed += 1
                    continue
                rejected.append({'row': change.row, 'reason': 'stale_row_sequence'})
                continue
            if change.operation == OP_WITHDRAW:
                former = (current or {}).get('physical_batch') or change.physical_batch
                merged[code] = {'sequence': change.sequence, 'physical_batch': former,
                               'withdrawn': True, 'operation': OP_WITHDRAW,
                               'effective_at': effective_at, 'reason': change.reason}
            else:
                merged[code] = {'sequence': change.sequence, 'physical_batch': change.physical_batch,
                               'withdrawn': False, 'operation': OP_UPSERT,
                               'effective_at': effective_at, 'reason': change.reason}
            applied.append(code)
    rejected.sort(key=lambda item: item['row'])
    return merged, sorted(set(applied)), rejected, replayed


def _state_signature(change):
    return (change.operation, change.sequence, change.physical_batch, change.reason)


def _same_state(current, change, effective_at):
    if current.get('sequence') != change.sequence:
        return False
    if change.operation == OP_WITHDRAW:
        return bool(current.get('withdrawn')) and current.get('operation') == OP_WITHDRAW
    return (not current.get('withdrawn') and current.get('operation') == OP_UPSERT
            and current.get('physical_batch') == change.physical_batch)


class BatchMappingRegistry:
    """``batch_mappings`` 版本流的写入与当时读取。"""

    stream = MAPPING_STREAM

    def apply_changes(self, tx, form):
        previous_edition = tx.edition(self.stream)
        head_generation = previous_edition.generation
        expected = form.get('expected_generation')
        expected_generation = whole(expected, 'expected_generation') if expected is not None else head_generation
        effective_at = whole(form.get('effective_at', previous_edition.starts), 'effective_at')
        merged, applied, rejected, replayed = consolidate_mappings(
            previous_edition.value or {}, form.get('changes'), effective_at)
        edition = tx.append(self.stream, expected_generation, effective_at, merged)
        return {'edition': edition.marker, 'applied': applied, 'rejected': rejected,
                'replayed': replayed, 'codes': len(merged)}

    def at(self, tx, at):
        edition = tx.edition(self.stream, at=at)
        return edition.marker, edition.value or {}

    def current(self, tx):
        edition = tx.edition(self.stream)
        return edition.marker, edition.value or {}


# 命名别名。
BatchMappingService = BatchMappingRegistry
