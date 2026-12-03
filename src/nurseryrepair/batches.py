"""别名模块：``nurseryrepair.batches`` —— 实物批次能力的统一入口。"""
from .batch_registry import (  # noqa: F401
    BatchRegistry, BatchQuoteService, BatchRegistrationService, BatchMappingRegistry,
    BatchRegistration, MappingChange, PhysicalBatchView, BatchQuoteRequest,
    aggregate_batches, consolidate_mappings, load_registrations)
from .batch_registry.service import quote_batch  # noqa: F401
from .coverage_planning.batch_allocation import decide_batch_offers  # noqa: F401
