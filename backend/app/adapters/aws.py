"""AWS billing CSV adapter."""

from backend.app.adapters.base import BaseAdapter, NormalizedCostRow


class AWSAdapter(BaseAdapter):
    """Adapter for AWS FOCUS-like CSV exports."""

    provider = "aws"
    required_columns = ("ChargePeriodStart", "ServiceName", "BilledCost", "Currency")

    def _parse_row(self, row: dict[str, str | None]) -> NormalizedCostRow:
        return NormalizedCostRow(
            provider=self.provider,
            service_name=self._require_str(row, "ServiceName"),
            service_category=self._clean_str(row.get("ServiceCategory")) or "Other",
            sub_account=self._clean_str(row.get("SubAccountId")),
            resource_id=self._clean_str(row.get("ResourceId")),
            charge_date=self._parse_date(row, "ChargePeriodStart"),
            usage_quantity=self._parse_decimal(
                row, "UsageQuantity", required=False, places="0.000001"
            ),
            usage_unit=self._clean_str(row.get("UsageUnit")),
            billed_cost=self._parse_decimal(row, "BilledCost", required=True, places="0.0001"),  # type: ignore[arg-type]
            currency=self._parse_currency(row, "Currency"),
            tags=self._parse_tags(row, "Tags"),
        )
