"""苗圃实物批次登记、批号对应关系与证据分层配苗报价。

规范实现位于本包；``nurseryrepair.batch_register`` 包以及
``nurseryrepair.batch`` / ``batch_ledger`` / ``batch_mapping`` /
``batch_quotes`` / ``physical_batch`` / ``batch_tracking`` /
``batch_correspondence`` 模块都是同一实现的兼容别名入口。
"""

from .contracts import (BatchQuoteRequest, BatchRegistration, MappingChange, PhysicalBatchView,
                         MAPPING_STREAM, REGISTRATION_STREAM)
from .inventory import (aggregate_batches, load_registrations,
                         resolve_physical_batches, dedupe_batch_registrations)
from .mapping import BatchMappingRegistry, BatchMappingService, consolidate_mappings
from .service import (BatchQuoteService, BatchRegistrationService, BatchLedger, BatchRegister,
                      BatchQuoteDesk, BatchQuoteRegistry, BatchRegistry, quote_batch)
from ..coverage_planning.batch_allocation import decide_batch_offers, plan_batch_offers

__all__ = ['BatchRegistry', 'BatchQuoteService', 'BatchRegistrationService', 'BatchLedger',
           'BatchRegister', 'BatchQuoteDesk', 'BatchQuoteRegistry', 'BatchMappingRegistry',
           'BatchMappingService', 'BatchRegistration', 'MappingChange', 'PhysicalBatchView',
           'BatchQuoteRequest', 'aggregate_batches', 'load_registrations',
           'resolve_physical_batches', 'dedupe_batch_registrations', 'consolidate_mappings',
           'decide_batch_offers', 'plan_batch_offers', 'quote_batch',
           'MAPPING_STREAM', 'REGISTRATION_STREAM']
