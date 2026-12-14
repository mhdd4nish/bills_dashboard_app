"""Azure billing CSV adapter."""

from backend.app.adapters.base import BaseAdapter, NormalizedCostRow


class AzureAdapter(BaseAdapter):
    """Adapter for Azure billing CSV exports."""

    provider = "azure"
    required_columns = ("Date", "MeterCategory", "CostInBillingCurrency", "Currency")

    def _parse_row(self, row: dict[str, str | None]) -> NormalizedCostRow:
        return NormalizedCostRow(
            provider=self.provider,
            service_name=self._require_str(row, "MeterCategory"),
            service_category="Other",
            sub_account=self._clean_str(row.get("SubscriptionName")),
            resource_id=self._clean_str(row.get("ResourceId")),
            charge_date=self._parse_date(row, "Date"),
            usage_quantity=self._parse_decimal(
                row, "UsageQuantity", required=False, places="0.000001"
            ),
            usage_unit=self._clean_str(row.get("UsageUnit")),
            billed_cost=self._parse_decimal(
                row, "CostInBillingCurrency", required=True, places="0.0001"
            ),  # type: ignore[arg-type]
            currency=self._parse_currency(row, "Currency"),
            tags=self._parse_tags(row, "Tags"),
        )
