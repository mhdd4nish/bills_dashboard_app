"""Snowflake billing CSV adapter."""

from backend.app.adapters.base import BaseAdapter, NormalizedCostRow


class SnowflakeAdapter(BaseAdapter):
    """Adapter for Snowflake usage and credit CSV exports."""

    provider = "snowflake"
    required_columns = ("USAGE_DATE", "SERVICE_TYPE", "USAGE_IN_CURRENCY", "Currency")

    def _parse_row(self, row: dict[str, str | None]) -> NormalizedCostRow:
        usage_qty = self._parse_decimal(row, "USAGE", required=False, places="0.000001")
        return NormalizedCostRow(
            provider=self.provider,
            service_name=self._require_str(row, "SERVICE_TYPE"),
            service_category="Other",
            sub_account=None,
            resource_id=self._clean_str(row.get("WAREHOUSE_NAME")),
            charge_date=self._parse_date(row, "USAGE_DATE"),
            usage_quantity=usage_qty,
            usage_unit="credits" if usage_qty is not None else None,
            billed_cost=self._parse_decimal(
                row, "USAGE_IN_CURRENCY", required=True, places="0.0001"
            ),  # type: ignore[arg-type]
            currency=self._parse_currency(row, "Currency"),
            tags={},
        )
