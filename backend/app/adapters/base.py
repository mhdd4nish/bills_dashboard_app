"""Base adapter interface, shared CSV parsing helpers, and normalized row types."""

from __future__ import annotations

import csv
import io
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, BinaryIO, TextIO


class MissingColumnsError(ValueError):
    """Raised when a CSV file is empty or missing required source columns."""


@dataclass(slots=True)
class BadRow:
    """Represents a rejected CSV row with its line number and reason."""

    row_number: int
    reason: str


@dataclass(slots=True)
class NormalizedCostRow:
    """Normalized cost record ready for database persistence."""

    provider: str
    service_name: str
    service_category: str
    sub_account: str | None
    resource_id: str | None
    charge_date: date
    usage_quantity: Decimal | None
    usage_unit: str | None
    billed_cost: Decimal
    currency: str
    tags: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ParseResult:
    """Output of an adapter's parse() call."""

    records: list[NormalizedCostRow]
    bad_rows: list[BadRow]


class BaseAdapter(ABC):
    """Abstract base class for billing platform CSV adapters."""

    provider: str
    required_columns: tuple[str, ...]

    def parse(self, file_obj: BinaryIO | TextIO) -> ParseResult:
        """Parse a CSV file-like object into normalized cost rows and bad-row errors."""
        text_stream = self._to_text_stream(file_obj)
        reader = csv.DictReader(text_stream)

        if not reader.fieldnames:
            raise MissingColumnsError("CSV file is empty or missing a header row.")

        missing = [col for col in self.required_columns if col not in reader.fieldnames]
        if missing:
            raise MissingColumnsError(
                f"Missing required column(s) for {self.provider}: {', '.join(missing)}"
            )

        records: list[NormalizedCostRow] = []
        bad_rows: list[BadRow] = []

        for row_number, row in enumerate(reader, start=2):
            try:
                records.append(self._parse_row(row))
            except ValueError as exc:
                bad_rows.append(BadRow(row_number=row_number, reason=str(exc)))

        return ParseResult(records=records, bad_rows=bad_rows)

    @abstractmethod
    def _parse_row(self, row: dict[str, str | None]) -> NormalizedCostRow:
        """Convert a single CSV row dict into a NormalizedCostRow or raise ValueError."""

    @staticmethod
    def _to_text_stream(file_obj: BinaryIO | TextIO) -> TextIO:
        sample = file_obj.read(0)
        if isinstance(sample, bytes):
            raw = file_obj.read()
            if isinstance(raw, bytes):
                return io.StringIO(raw.decode("utf-8-sig"))
        return file_obj  # type: ignore[return-value]

    @staticmethod
    def _clean_str(value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped if stripped else None

    @classmethod
    def _require_str(cls, row: dict[str, str | None], col: str) -> str:
        val = cls._clean_str(row.get(col))
        if val is None:
            raise ValueError(f"Missing required value for '{col}'")
        return val

    @classmethod
    def _parse_date(cls, row: dict[str, str | None], col: str) -> date:
        raw = cls._require_str(row, col)
        # Support YYYY-MM-DD or ISO datetime prefix (e.g. 2026-10-01T00:00:00Z)
        date_part = raw[:10]
        try:
            return date.fromisoformat(date_part)
        except ValueError as exc:
            raise ValueError(f"Invalid date in '{col}': '{raw}'") from exc

    @classmethod
    def _parse_decimal(
        cls,
        row: dict[str, str | None],
        col: str,
        *,
        required: bool = True,
        places: str | None = None,
    ) -> Decimal | None:
        raw = cls._clean_str(row.get(col))
        if raw is None:
            if required:
                raise ValueError(f"Missing required numeric value for '{col}'")
            return None
        try:
            dec = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid number in '{col}': '{raw}'") from exc
        if not dec.is_finite():
            raise ValueError(f"Non-finite number in '{col}': '{raw}'")
        if places is not None:
            dec = dec.quantize(Decimal(places), rounding=ROUND_HALF_UP)
        return dec

    @classmethod
    def _parse_currency(cls, row: dict[str, str | None], col: str) -> str:
        currency = cls._require_str(row, col).upper()
        if currency != "USD":
            raise ValueError(f"Unsupported currency '{currency}'; only USD is supported")
        return currency

    @classmethod
    def _parse_tags(cls, row: dict[str, str | None], col: str) -> dict[str, Any]:
        raw = cls._clean_str(row.get(col))
        if raw is None:
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in '{col}'") from exc
        if not isinstance(parsed, dict):
            raise ValueError(f"Tags in '{col}' must be a JSON object")
        return parsed
