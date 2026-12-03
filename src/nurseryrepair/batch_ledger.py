"""别名模块：实物批次台账（batch ledger）。实现见 ``batch_registry`` 包。"""
from .batch_registry import (  # noqa: F401
    BatchRegistry, BatchQuoteService, BatchRegistrationService, BatchMappingRegistry,
    BatchRegistration, MappingChange, PhysicalBatchView, BatchQuoteRequest,
    aggregate_batches, consolidate_mappings, load_registrations)
from .batch_registry.service import quote_batch  # noqa: F401
