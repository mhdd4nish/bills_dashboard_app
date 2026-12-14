"""Adapter registry for supported billing platforms."""

from backend.app.adapters.aws import AWSAdapter
from backend.app.adapters.azure import AzureAdapter
from backend.app.adapters.base import BaseAdapter
from backend.app.adapters.databricks import DatabricksAdapter
from backend.app.adapters.snowflake import SnowflakeAdapter

ADAPTER_REGISTRY: dict[str, type[BaseAdapter]] = {
    "aws": AWSAdapter,
    "azure": AzureAdapter,
    "snowflake": SnowflakeAdapter,
    "databricks": DatabricksAdapter,
}


def get_adapter(provider: str) -> BaseAdapter:
    """Return an instantiated adapter for the given provider name."""
    key = provider.strip().lower()
    adapter_cls = ADAPTER_REGISTRY.get(key)
    if adapter_cls is None:
        supported = ", ".join(sorted(ADAPTER_REGISTRY.keys()))
        raise ValueError(f"Unsupported provider '{provider}'. Supported: {supported}")
    return adapter_cls()
