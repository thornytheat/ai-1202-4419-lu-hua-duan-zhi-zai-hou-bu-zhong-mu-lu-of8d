"""别名模块：批号对应关系（batch mapping）的写入与读取。

实现见 :mod:`nurseryrepair.batch_registry.mapping` 与
:mod:`nurseryrepair.batch_registry.service`。
"""
from .batch_registry.mapping import BatchMappingRegistry, consolidate_mappings  # noqa: F401
from .batch_registry.contracts import MappingChange, MAPPING_STREAM  # noqa: F401
from .batch_registry.service import BatchRegistry, BatchQuoteService  # noqa: F401
