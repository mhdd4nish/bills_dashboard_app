import io
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from backend.app.adapters import get_adapter
from backend.app.adapters.base import MissingColumnsError


def test_registry_lookup_and_unknown_provider() -> None:
    assert get_adapter("AWS").provider == "aws"
    assert get_adapter("azure").provider == "azure"
    assert get_adapter("Snowflake").provider == "snowflake"
    assert get_adapter("databricks").provider == "databricks"

    with pytest.raises(ValueError, match="Unsupported provider"):
        get_adapter("gcp")


def test_aws_adapter_parses_valid_and_negative_credit_rows() -> None:
    csv_data = (
        "ChargePeriodStart,ServiceName,ServiceCategory,SubAccountId,ResourceId,UsageQuantity,UsageUnit,BilledCost,Currency,Tags\n"
        '2026-10-01,AmazonEC2,Compute,acct-1,i-123,10.5,Hrs,25.50,USD,"{""team"": ""Platform""}"\n'
        "2026-10-02,AmazonS3,,acct-1,b-1,,, -5.00,USD,\n"
    )
    result = get_adapter("aws").parse(io.StringIO(csv_data))
    assert len(result.bad_rows) == 0
    assert len(result.records) == 2

    r0 = result.records[0]
    assert r0.provider == "aws"
    assert r0.service_name == "AmazonEC2"
    assert r0.service_category == "Compute"
    assert r0.sub_account == "acct-1"
    assert r0.resource_id == "i-123"
    assert r0.charge_date == date(2026, 10, 1)
    assert r0.usage_quantity == Decimal("10.500000")
    assert r0.usage_unit == "Hrs"
    assert r0.billed_cost == Decimal("25.5000")
    assert r0.tags == {"team": "Platform"}

    r1 = result.records[1]
    assert r1.service_category == "Other"
    assert r1.billed_cost == Decimal("-5.0000")
    assert r1.tags == {}


def test_azure_adapter_mapping() -> None:
    csv_data = (
        "Date,MeterCategory,SubscriptionName,ResourceId,UsageQuantity,UsageUnit,CostInBillingCurrency,Currency,Tags\n"
        '2026-10-05,Virtual Machines,sub-core,vm-1,4,Hrs,18.75,USD,"{""env"": ""prod""}"\n'
    )
    result = get_adapter("azure").parse(io.StringIO(csv_data))
    assert len(result.bad_rows) == 0
    assert len(result.records) == 1
    rec = result.records[0]
    assert rec.provider == "azure"
    assert rec.service_name == "Virtual Machines"
    assert rec.service_category == "Other"
    assert rec.sub_account == "sub-core"
    assert rec.resource_id == "vm-1"
    assert rec.billed_cost == Decimal("18.7500")


def test_snowflake_adapter_mapping_and_credits_unit() -> None:
    csv_data = (
        "USAGE_DATE,SERVICE_TYPE,WAREHOUSE_NAME,USAGE,USAGE_IN_CURRENCY,Currency\n"
        "2026-11-10,COMPUTE,ANALYTICS_WH,12.5,37.50,USD\n"
    )
    result = get_adapter("snowflake").parse(io.StringIO(csv_data))
    assert len(result.bad_rows) == 0
    rec = result.records[0]
    assert rec.provider == "snowflake"
    assert rec.service_name == "COMPUTE"
    assert rec.resource_id == "ANALYTICS_WH"
    assert rec.usage_quantity == Decimal("12.500000")
    assert rec.usage_unit == "credits"
    assert rec.billed_cost == Decimal("37.5000")


def test_databricks_adapter_computes_cost_from_dbu_and_list_price() -> None:
    csv_data = (
        "usage_date,sku_name,workspace_id,cluster_id,usage_quantity,list_price,currency,custom_tags\n"
        '2026-09-15,ALL_PURPOSE_COMPUTE,ws-ml,cluster-1,100,0.55,USD,"{""team"": ""ML""}"\n'
    )
    result = get_adapter("databricks").parse(io.StringIO(csv_data))
    assert len(result.bad_rows) == 0
    rec = result.records[0]
    assert rec.provider == "databricks"
    assert rec.service_name == "ALL_PURPOSE_COMPUTE"
    assert rec.sub_account == "ws-ml"
    assert rec.resource_id == "cluster-1"
    assert rec.usage_unit == "DBU"
    assert rec.billed_cost == Decimal("55.0000")
    assert rec.tags == {"team": "ML"}


def test_bad_rows_are_counted_and_valid_rows_still_load() -> None:
    csv_data = (
        "ChargePeriodStart,ServiceName,BilledCost,Currency\n"
        "2026-10-01,AmazonEC2,10.00,USD\n"
        "2026-10-01,AmazonEC2,10.00,EUR\n"
        "not-a-date,AmazonS3,5.00,USD\n"
        "2026-10-02,AmazonRDS,abc,USD\n"
        "2026-10-03,,12.00,USD\n"
    )
    result = get_adapter("aws").parse(io.StringIO(csv_data))
    assert len(result.records) == 1
    assert len(result.bad_rows) == 4
    assert result.bad_rows[0].row_number == 3
    assert "USD" in result.bad_rows[0].reason
    assert result.bad_rows[1].row_number == 4
    assert "Invalid date" in result.bad_rows[1].reason


def test_missing_required_source_column_rejects_file() -> None:
    csv_data = "ChargePeriodStart,ServiceName,Currency\n2026-10-01,AmazonEC2,USD\n"
    with pytest.raises(MissingColumnsError, match="BilledCost"):
        get_adapter("aws").parse(io.StringIO(csv_data))


def test_generated_sample_csvs_parse_cleanly() -> None:
    sample_dir = Path(__file__).resolve().parent.parent / "data" / "sample"
    if not sample_dir.exists():
        pytest.skip("Sample CSVs not generated")

    for provider in ("aws", "azure", "snowflake", "databricks"):
        csv_path = sample_dir / f"{provider}.csv"
        with csv_path.open("rb") as f:
            result = get_adapter(provider).parse(f)
        assert len(result.records) == 5000
        assert len(result.bad_rows) == 0
