"""兼容性别名包：``batch_register`` 等价于 :mod:`nurseryrepair.batch_registry`。

任务叙述中的“批次登记/补登”也常以 batch_register 命名；真正实现位于
``batch_registry`` 包，这里仅做再导出，避免两套实现漂移。
"""

from ..batch_registry import (  # noqa: F401
    BatchQuoteRequest, BatchQuoteService, BatchRegistration, BatchRegistrationService,
    BatchMappingRegistry, BatchRegistry, PhysicalBatchView, MAPPING_STREAM, REGISTRATION_STREAM,
    aggregate_batches, consolidate_mappings, load_registrations)
from ..batch_registry.service import quote_batch  # noqa: F401

__all__ = ['BatchRegistry', 'BatchQuoteService', 'BatchRegistrationService', 'BatchMappingRegistry',
           'BatchRegistration', 'MappingChange', 'PhysicalBatchView', 'BatchQuoteRequest',
           'aggregate_batches', 'load_registrations', 'consolidate_mappings', 'quote_batch',
           'MAPPING_STREAM', 'REGISTRATION_STREAM']
