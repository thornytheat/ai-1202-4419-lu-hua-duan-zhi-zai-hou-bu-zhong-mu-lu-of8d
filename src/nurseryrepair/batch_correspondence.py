"""别名模块：批号对应关系（batch correspondence）的补正与撤回。"""
from .batch_registry.mapping import BatchMappingRegistry, consolidate_mappings  # noqa: F401
from .batch_registry.contracts import MappingChange, MAPPING_STREAM  # noqa: F401
from .batch_registry.service import BatchRegistry  # noqa: F401
