"""Tax engines: US sales tax and India GST (CGST+SGST intra-state, IGST inter-state)."""
from ..models import Organization, TaxRate
from ..money import pct_of


def is_intra_state(org: Organization, place_of_supply: str | None) -> bool:
    return (place_of_supply or org.state_code) == org.state_code


def tax_components(
    org: Organization, tax_rate: TaxRate | None, net: int, doc_type: str, place_of_supply: str | None
) -> dict[str, int]:
    """Split the tax on `net` (minor units) into ledger components.

    Keys are system-account keys. The special key "capitalize" means the tax is part of the
    cost of the purchase (US sales tax paid on a bill) and is added to the line's expense account.
    """
    if tax_rate is None or tax_rate.rate == 0 or net == 0:
        return {}
    rate = tax_rate.rate
    if tax_rate.kind == "gst":
        side = "output" if doc_type == "invoice" else "input"
        if is_intra_state(org, place_of_supply):
            half = rate / 2
            return {f"{side}_cgst": pct_of(net, half), f"{side}_sgst": pct_of(net, half)}
        return {f"{side}_igst": pct_of(net, rate)}
    if tax_rate.kind == "sales_tax":
        amt = pct_of(net, rate)
        return {"sales_tax_payable": amt} if doc_type == "invoice" else {"capitalize": amt}
    raise ValueError(f"Unknown tax kind {tax_rate.kind}")
