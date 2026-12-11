"""Deterministic manual operations ledger. No brokerage or balance integration."""

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext


class InvalidLedger(ValueError):
    """Inconsistent or unsupported operation."""


class MissingOperation(LookupError):
    """The requested entry is not in this user's journal."""


@dataclass
class Inventory:
    quantity: Decimal = Decimal(0)
    cost: Decimal = Decimal(0)


def usd(value: Decimal) -> str:
    cents = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    return format(cents if cents else Decimal("0.00"), "f")


def evaluate(operations: list[dict]) -> list[dict]:
    """Replay chronological operations with a weighted-average cost basis per asset."""
    result = []
    inventories: dict[str, Inventory] = {}
    with localcontext() as ctx:
        ctx.prec = 80
        for row in operations:
            item = dict(row)
            gross = realized = None
            if not row["voided"]:
                holding = inventories.setdefault(row["symbol"], Inventory())
                qty, price, fee = (Decimal(row[key]) for key in ("quantity", "price", "fee"))
                gross = qty * price
                if row["side"] == "buy":
                    holding.quantity += qty
                    holding.cost += gross + fee
                else:
                    if qty > holding.quantity:
                        raise InvalidLedger("Недостаточно количества в журнале на дату продажи.")
                    if fee > gross:
                        raise InvalidLedger("Комиссия продажи не может превышать её сумму.")
                    basis = (
                        holding.cost
                        if qty == holding.quantity
                        else holding.cost * qty / holding.quantity
                    )
                    holding.quantity -= qty
                    holding.cost -= basis
                    realized = gross - fee - basis
            item.update(
                voided=bool(row["voided"]),
                gross_usd=usd(gross) if gross is not None else None,
                realized_usd=usd(realized) if realized is not None else None,
            )
            result.append(item)
    return result


def period_report(operations: list[dict], start: str, end: str) -> dict:
    rows = [row for row in evaluate(operations) if start <= row["day"] <= end]
    buys = sum(1 for row in rows if not row["voided"] and row["side"] == "buy")
    sales = [Decimal(row["realized_usd"]) for row in rows if row["realized_usd"] is not None]
    with localcontext() as ctx:
        ctx.prec = 80
        result = usd(sum(sales, Decimal(0))) if sales else None
    return {
        "start": start,
        "end": end,
        "buy_count": buys,
        "sale_count": len(sales),
        "realized_usd": result,
        "records": len(rows),
        "items": list(reversed(rows)),
    }
