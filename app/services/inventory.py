"""Inventory: quantities and value per item using weighted-average cost.

Every change goes through `move()`, which writes an InventoryMovement and updates the item's
running quantity and value. The general ledger's Inventory account always equals the sum of
item stock values, because each movement is posted in the same journal entry as its value.
"""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Account, InventoryMovement, Item, Organization
from ..money import from_minor, to_minor
from .ledger import Line, LedgerError, audit, post_entry, system_account


def lock(db: Session, item: Item) -> Item:
    db.flush()
    db.refresh(item, with_for_update=True)
    return item


def cost_of_removal(item: Item, qty: Decimal) -> int:
    """Value (base minor units) leaving stock when `qty` units go out at average cost."""
    if qty > item.qty_on_hand:
        raise LedgerError(f"Not enough stock of '{item.name}': {item.qty_on_hand.normalize():f} on hand, "
                          f"{qty.normalize():f} needed")
    if qty == item.qty_on_hand:
        return item.stock_value  # clear the remaining value exactly
    return int((Decimal(item.stock_value) * qty / item.qty_on_hand).quantize(Decimal(1), ROUND_HALF_UP))


def value_of_return(item: Item, qty: Decimal) -> int:
    """Value for units coming back into stock (sales return): current average, else purchase price."""
    if item.qty_on_hand > 0:
        unit = Decimal(item.stock_value) / item.qty_on_hand
    else:
        unit = Decimal(to_minor(item.purchase_price or 0))
    return int((unit * qty).quantize(Decimal(1), ROUND_HALF_UP))


def move(db: Session, org: Organization, item: Item, on: date, qty: Decimal, value: int,
         source_type: str, source_id: int | None, note: str | None = None) -> InventoryMovement:
    new_qty = item.qty_on_hand + qty
    if new_qty < 0:
        raise LedgerError(f"Not enough stock of '{item.name}' for this change")
    item.qty_on_hand = new_qty
    item.stock_value += value
    m = InventoryMovement(org_id=org.id, item_id=item.id, date=on, qty=qty, value=value,
                          source_type=source_type, source_id=source_id, note=note)
    db.add(m)
    return m


def reverse_movements(db: Session, org: Organization, source_type: str, source_id: int, on: date) -> None:
    rows = db.execute(select(InventoryMovement).where(
        InventoryMovement.org_id == org.id, InventoryMovement.source_type == source_type,
        InventoryMovement.source_id == source_id)).scalars().all()
    for m in rows:
        item = lock(db, db.get(Item, m.item_id))
        try:
            move(db, org, item, on, -m.qty, -m.value, "void", source_id, f"Void of {source_type} #{source_id}")
        except LedgerError:
            raise LedgerError(f"Cannot void: stock of '{item.name}' from this document has already been used")


def adjust(db: Session, org: Organization, item: Item, *, on: date, qty_change: Decimal,
           unit_cost: Decimal | None, account_id: int | None, reason: str | None, user_id: int | None):
    """Stock count correction or opening stock. Increases need a unit cost (defaults to average)."""
    if not item.tracked:
        raise LedgerError("Only inventory items carry stock")
    if qty_change == 0:
        raise LedgerError("Quantity change cannot be zero")
    lock(db, item)
    if qty_change > 0:
        value = to_minor(unit_cost * qty_change) if unit_cost is not None else value_of_return(item, qty_change)
    else:
        value = -cost_of_removal(item, -qty_change)
    inv = system_account(db, org.id, "inventory").id
    if account_id:
        acct = db.get(Account, account_id)
        if acct is None or acct.org_id != org.id or acct.type not in ("expense", "equity", "income") \
                or acct.subtype == "bank" or acct.system_key == "retained_earnings":
            raise LedgerError("Use an adjustment expense account, or an equity account for opening stock")
    offset = account_id or system_account(db, org.id, "inventory_adjustment").id
    lines = ([Line(inv, debit=value), Line(offset, credit=value)] if value > 0
             else [Line(offset, debit=-value), Line(inv, credit=-value)])
    entry = None
    if value:
        entry = post_entry(db, org, entry_date=on, lines=lines, user_id=user_id, source_type="adjustment",
                           memo=f"Stock adjustment: {item.name}" + (f" ({reason})" if reason else ""))
    m = move(db, org, item, on, qty_change, value, "adjustment", entry.id if entry else None, reason)
    m.journal_entry_id = entry.id if entry else None
    audit(db, org.id, user_id, "adjust_stock", "item", item.id, {"qty": str(qty_change), "value": value})
    return m


def stock_report(db: Session, org: Organization, as_of: date) -> dict:
    sums = dict((iid, (q, v)) for iid, q, v in db.execute(
        select(InventoryMovement.item_id, func.count(), func.coalesce(func.sum(InventoryMovement.value), 0))
        .where(InventoryMovement.org_id == org.id, InventoryMovement.date <= as_of)
        .group_by(InventoryMovement.item_id)).all())
    rows, total = [], 0
    items = db.execute(select(Item).where(Item.org_id == org.id, Item.kind == "inventory").order_by(Item.name)).scalars()
    for it in items:
        # quantities are exact decimals stored as text, so add them in Python
        qty = sum((m.qty for m in db.execute(select(InventoryMovement).where(
            InventoryMovement.item_id == it.id, InventoryMovement.date <= as_of)).scalars()), Decimal(0))
        value = int(sums.get(it.id, (0, 0))[1])
        total += value
        rows.append({"item_id": it.id, "name": it.name, "sku": it.sku, "unit": it.unit, "qty": qty,
                     "value": from_minor(value),
                     "avg_cost": from_minor(int(value / qty)) if qty else from_minor(0),
                     "reorder": bool(it.reorder_level is not None and qty <= it.reorder_level)})
    return {"as_of": as_of, "rows": rows, "total_value": from_minor(total)}
