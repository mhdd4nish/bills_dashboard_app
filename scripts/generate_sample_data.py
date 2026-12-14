"""Generate deterministic sample billing CSVs and seed ownership rules.

Produces 4 CSV files (~5,000 rows each, ~20,000 rows total) covering
2026-07-01 through 2026-12-14, plus seed_ownership_rules.json.
"""

from __future__ import annotations

import csv
import json
import random
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

SEED = 42
START_DATE = date(2026, 7, 1)
END_DATE = date(2026, 12, 14)
ROWS_PER_PLATFORM = 5000
TEAMS = ["Platform", "Data", "Backend", "ML", "Security"]

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "data" / "sample"


def _all_dates(start: date, end: date) -> list[date]:
    days = (end - start).days + 1
    return [start + timedelta(days=i) for i in range(days)]


def _q(val: float, places: str = "0.0001") -> Decimal:
    return Decimal(str(val)).quantize(Decimal(places), rounding=ROUND_HALF_UP)


def generate_seed_rules() -> list[dict[str, str]]:
    """Return deterministic ownership rules for all 4 platforms."""
    return [
        # AWS account & resource rules
        {"provider": "aws", "match_type": "account", "match_value": "aws-prod-platform", "team": "Platform"},
        {"provider": "aws", "match_type": "account", "match_value": "aws-prod-backend", "team": "Backend"},
        {"provider": "aws", "match_type": "resource", "match_value": "i-sec-guardduty-01", "team": "Security"},
        {"provider": "aws", "match_type": "tag", "match_value": "workload=ml-training", "team": "ML"},
        # Azure subscription & resource rules
        {"provider": "azure", "match_type": "account", "match_value": "sub-platform-core", "team": "Platform"},
        {"provider": "azure", "match_type": "account", "match_value": "sub-backend-api", "team": "Backend"},
        {"provider": "azure", "match_type": "resource", "match_value": "az-sec-sentinel-01", "team": "Security"},
        {"provider": "azure", "match_type": "tag", "match_value": "domain=analytics", "team": "Data"},
        # Snowflake warehouse -> team rules
        {"provider": "snowflake", "match_type": "resource", "match_value": "DATA_ETL_WH", "team": "Data"},
        {"provider": "snowflake", "match_type": "resource", "match_value": "ANALYTICS_WH", "team": "Data"},
        {"provider": "snowflake", "match_type": "resource", "match_value": "ML_FEATURE_WH", "team": "ML"},
        {"provider": "snowflake", "match_type": "resource", "match_value": "PLATFORM_OPS_WH", "team": "Platform"},
        {"provider": "snowflake", "match_type": "resource", "match_value": "SEC_AUDIT_WH", "team": "Security"},
        # Databricks workspace & cluster rules
        {"provider": "databricks", "match_type": "account", "match_value": "ws-ml-prod", "team": "ML"},
        {"provider": "databricks", "match_type": "account", "match_value": "ws-data-eng", "team": "Data"},
        {"provider": "databricks", "match_type": "resource", "match_value": "cluster-platform-jobs", "team": "Platform"},
    ]


def generate_aws(rng: random.Random, dates: list[date], out_path: Path) -> tuple[Decimal, Decimal]:
    """Generate ~5,000 AWS cost rows. Returns (total_cost, unowned_cost)."""
    services = [
        ("AmazonEC2", "Compute", "Hrs", (15.0, 95.0)),
        ("AmazonRDS", "Database", "Hrs", (12.0, 70.0)),
        ("AmazonS3", "Storage", "GB-Mo", (4.0, 35.0)),
        ("AWSLambda", "Compute", "Requests", (2.0, 20.0)),
        ("AmazonGuardDuty", "Security", "Events", (8.0, 40.0)),
    ]
    owned_profiles = [
        ("aws-prod-platform", "i-plat-eks-01", {}),
        ("aws-prod-backend", "i-back-api-02", {}),
        ("aws-shared-01", "i-sec-guardduty-01", {}),
        ("aws-shared-01", "i-ml-gpu-04", {"workload": "ml-training"}),
        ("aws-shared-02", "i-data-lake-03", {"team": "Data"}),
    ]
    unowned_profile = ("aws-sandbox-99", "i-sandbox-misc", {})

    fieldnames = [
        "ChargePeriodStart",
        "ServiceName",
        "ServiceCategory",
        "SubAccountId",
        "ResourceId",
        "UsageQuantity",
        "UsageUnit",
        "BilledCost",
        "Currency",
        "Tags",
    ]
    total_cost = Decimal("0")
    unowned_cost = Decimal("0")

    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for _ in range(ROWS_PER_PLATFORM):
            d = rng.choice(dates)
            svc, cat, unit, (lo, hi) = rng.choice(services)
            is_unowned = rng.random() < 0.10
            if is_unowned:
                acct, res, tags = unowned_profile
            else:
                acct, res, tags = rng.choice(owned_profiles)

            qty = _q(rng.uniform(1.0, 200.0), "0.000001")
            cost = _q(rng.uniform(lo, hi))
            total_cost += cost
            if is_unowned:
                unowned_cost += cost

            writer.writerow(
                {
                    "ChargePeriodStart": d.isoformat(),
                    "ServiceName": svc,
                    "ServiceCategory": cat,
                    "SubAccountId": acct,
                    "ResourceId": res,
                    "UsageQuantity": str(qty),
                    "UsageUnit": unit,
                    "BilledCost": str(cost),
                    "Currency": "USD",
                    "Tags": json.dumps(tags),
                }
            )
    return total_cost, unowned_cost


def generate_azure(rng: random.Random, dates: list[date], out_path: Path) -> tuple[Decimal, Decimal]:
    """Generate ~5,000 Azure cost rows. Returns (total_cost, unowned_cost)."""
    services = [
        ("Virtual Machines", "Hrs", (14.0, 88.0)),
        ("Azure SQL Database", "DTU", (10.0, 65.0)),
        ("Storage Accounts", "GB", (3.0, 30.0)),
        ("Azure Kubernetes Service", "Hrs", (12.0, 55.0)),
        ("Microsoft Sentinel", "GB", (9.0, 42.0)),
    ]
    owned_profiles = [
        ("sub-platform-core", "az-plat-vm-01", {}),
        ("sub-backend-api", "az-back-sql-02", {}),
        ("sub-shared-sec", "az-sec-sentinel-01", {}),
        ("sub-shared-data", "az-data-synapse-01", {"domain": "analytics"}),
        ("sub-shared-ml", "az-ml-compute-01", {"team": "ML"}),
    ]
    unowned_profile = ("sub-legacy-untagged", "az-legacy-vm-99", {})

    fieldnames = [
        "Date",
        "MeterCategory",
        "SubscriptionName",
        "ResourceId",
        "UsageQuantity",
        "UsageUnit",
        "CostInBillingCurrency",
        "Currency",
        "Tags",
    ]
    total_cost = Decimal("0")
    unowned_cost = Decimal("0")

    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for _ in range(ROWS_PER_PLATFORM):
            d = rng.choice(dates)
            svc, unit, (lo, hi) = rng.choice(services)
            is_unowned = rng.random() < 0.10
            if is_unowned:
                sub, res, tags = unowned_profile
            else:
                sub, res, tags = rng.choice(owned_profiles)

            qty = _q(rng.uniform(1.0, 150.0), "0.000001")
            cost = _q(rng.uniform(lo, hi))
            total_cost += cost
            if is_unowned:
                unowned_cost += cost

            writer.writerow(
                {
                    "Date": d.isoformat(),
                    "MeterCategory": svc,
                    "SubscriptionName": sub,
                    "ResourceId": res,
                    "UsageQuantity": str(qty),
                    "UsageUnit": unit,
                    "CostInBillingCurrency": str(cost),
                    "Currency": "USD",
                    "Tags": json.dumps(tags),
                }
            )
    return total_cost, unowned_cost


def generate_snowflake(
    rng: random.Random, dates: list[date], out_path: Path
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Generate ~5,000 Snowflake cost rows with a November spike.

    Returns (total_cost, unowned_cost, oct_cost, nov_cost).
    """
    services = ["COMPUTE", "STORAGE", "CLOUD_SERVICES", "AUTOMATIC_CLUSTERING"]
    owned_warehouses = ["DATA_ETL_WH", "ANALYTICS_WH", "ML_FEATURE_WH", "PLATFORM_OPS_WH", "SEC_AUDIT_WH"]
    unowned_warehouse = "ADHOC_UNASSIGNED_WH"

    fieldnames = [
        "USAGE_DATE",
        "SERVICE_TYPE",
        "WAREHOUSE_NAME",
        "USAGE",
        "USAGE_IN_CURRENCY",
        "Currency",
    ]
    total_cost = Decimal("0")
    unowned_cost = Decimal("0")
    oct_cost = Decimal("0")
    nov_cost = Decimal("0")

    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for _ in range(ROWS_PER_PLATFORM):
            d = rng.choice(dates)
            svc = rng.choice(services)
            is_unowned = rng.random() < 0.10
            wh = unowned_warehouse if is_unowned else rng.choice(owned_warehouses)

            credits = rng.uniform(2.0, 22.0)
            # Plant a clear November spike in COMPUTE on ANALYTICS_WH and ML_FEATURE_WH
            if d.month == 11 and svc == "COMPUTE" and wh in {"ANALYTICS_WH", "ML_FEATURE_WH"}:
                credits *= 4.2

            usage_qty = _q(credits, "0.000001")
            cost = _q(credits * 3.0)  # $3.00 per credit

            total_cost += cost
            if is_unowned:
                unowned_cost += cost
            if d.month == 10:
                oct_cost += cost
            elif d.month == 11:
                nov_cost += cost

            writer.writerow(
                {
                    "USAGE_DATE": d.isoformat(),
                    "SERVICE_TYPE": svc,
                    "WAREHOUSE_NAME": wh,
                    "USAGE": str(usage_qty),
                    "USAGE_IN_CURRENCY": str(cost),
                    "Currency": "USD",
                }
            )
    return total_cost, unowned_cost, oct_cost, nov_cost


def generate_databricks(rng: random.Random, dates: list[date], out_path: Path) -> tuple[Decimal, Decimal]:
    """Generate ~5,000 Databricks cost rows. Returns (total_cost, unowned_cost)."""
    skus = [
        ("ALL_PURPOSE_COMPUTE", 0.55),
        ("JOBS_COMPUTE", 0.15),
        ("SQL_WAREHOUSE", 0.22),
        ("DLT_CORE", 0.20),
    ]
    owned_profiles = [
        ("ws-ml-prod", "cluster-ml-train-01", {}),
        ("ws-data-eng", "cluster-data-etl-01", {}),
        ("ws-shared-01", "cluster-platform-jobs", {}),
        ("ws-shared-02", "cluster-backend-01", {"team": "Backend"}),
        ("ws-shared-03", "cluster-sec-scan-01", {"team": "Security"}),
    ]
    unowned_profile = ("ws-sandbox", "cluster-sandbox-99", {})

    fieldnames = [
        "usage_date",
        "sku_name",
        "workspace_id",
        "cluster_id",
        "usage_quantity",
        "list_price",
        "currency",
        "custom_tags",
    ]
    total_cost = Decimal("0")
    unowned_cost = Decimal("0")

    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for _ in range(ROWS_PER_PLATFORM):
            d = rng.choice(dates)
            sku, price = rng.choice(skus)
            is_unowned = rng.random() < 0.10
            if is_unowned:
                ws, cluster, tags = unowned_profile
            else:
                ws, cluster, tags = rng.choice(owned_profiles)

            dbus = _q(rng.uniform(20.0, 280.0), "0.000001")
            list_price = _q(price, "0.0001")
            cost = (dbus * list_price).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

            total_cost += cost
            if is_unowned:
                unowned_cost += cost

            writer.writerow(
                {
                    "usage_date": d.isoformat(),
                    "sku_name": sku,
                    "workspace_id": ws,
                    "cluster_id": cluster,
                    "usage_quantity": str(dbus),
                    "list_price": str(list_price),
                    "currency": "USD",
                    "custom_tags": json.dumps(tags),
                }
            )
    return total_cost, unowned_cost


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    dates = _all_dates(START_DATE, END_DATE)

    aws_total, aws_unowned = generate_aws(rng, dates, OUTPUT_DIR / "aws.csv")
    az_total, az_unowned = generate_azure(rng, dates, OUTPUT_DIR / "azure.csv")
    sf_total, sf_unowned, sf_oct, sf_nov = generate_snowflake(rng, dates, OUTPUT_DIR / "snowflake.csv")
    db_total, db_unowned = generate_databricks(rng, dates, OUTPUT_DIR / "databricks.csv")

    rules_path = OUTPUT_DIR / "seed_ownership_rules.json"
    rules_path.write_text(json.dumps(generate_seed_rules(), indent=2), encoding="utf-8")

    grand_total = aws_total + az_total + sf_total + db_total
    grand_unowned = aws_unowned + az_unowned + sf_unowned + db_unowned
    unowned_pct = (grand_unowned / grand_total * Decimal("100")).quantize(Decimal("0.01"))

    print(f"Generated 4 CSVs ({ROWS_PER_PLATFORM * 4} rows) in {OUTPUT_DIR}")
    print(f"Total spend: ${grand_total:,.2f} | Unowned: ${grand_unowned:,.2f} ({unowned_pct}%)")
    print(f"Snowflake Oct: ${sf_oct:,.2f} -> Nov: ${sf_nov:,.2f}")
    print(f"Seed ownership rules written to {rules_path}")


if __name__ == "__main__":
    main()
