"""别名模块：苗圃实物批次视图与去重聚合（physical batch）。"""
from .batch_registry.contracts import PhysicalBatchView, BatchRegistration  # noqa: F401
from .batch_registry.inventory import aggregate_batches, load_registrations  # noqa: F401
from .coverage_planning.batch_allocation import BatchSupply, decide_batch_offers  # noqa: F401
