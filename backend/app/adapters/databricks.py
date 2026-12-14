"""Databricks billing CSV adapter."""

from decimal import Decimal, ROUND_HALF_UP

from backend.app.adapters.base import BaseAdapter, NormalizedCostRow


class DatabricksAdapter(BaseAdapter):
    """Adapter for Databricks DBU usage CSV exports."""

    provider = "databricks"
    required_columns = ("usage_date", "sku_name", "usage_quantity", "list_price", "currency")

    def _parse_row(self, row: dict[str, str | None]) -> NormalizedCostRow:
        usage_qty = self._parse_decimal(row, "usage_quantity", required=True, places="0.000001")
        list_price = self._parse_decimal(row, "list_price", required=True)
        assert usage_qty is not None and list_price is not None
        billed_cost = (usage_qty * list_price).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )

        return NormalizedCostRow(
            provider=self.provider,
            service_name=self._require_str(row, "sku_name"),
            service_category="Other",
            sub_account=self._clean_str(row.get("workspace_id")),
            resource_id=self._clean_str(row.get("cluster_id")),
            charge_date=self._parse_date(row, "usage_date"),
            usage_quantity=usage_qty,
            usage_unit="DBU",
            billed_cost=billed_cost,
            currency=self._parse_currency(row, "currency"),
            tags=self._parse_tags(row, "custom_tags"),
        )
