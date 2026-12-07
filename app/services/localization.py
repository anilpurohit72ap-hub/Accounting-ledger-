"""Country data: states, charts of accounts, default tax rates, ID validation."""
import re
from decimal import Decimal

SUPPORTED_COUNTRIES = {
    "US": {"name": "United States", "currency": "USD", "fy_start": 1},
    "IN": {"name": "India", "currency": "INR", "fy_start": 4},  # Indian FY: April-March
}

CURRENCIES = ["USD", "INR", "EUR", "GBP", "AED", "SGD", "CAD", "AUD", "JPY", "CNY"]

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}

# GST state codes (first two digits of a GSTIN)
IN_STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
    "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory", "96": "Other Country (export)",
}

STATES = {"US": US_STATES, "IN": IN_STATES}

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
EIN_RE = re.compile(r"^\d{2}-?\d{7}$")


def validate_tax_id(country: str, tax_id: str | None, state_code: str | None = None) -> str | None:
    """Return an error message, or None if valid/empty."""
    if not tax_id:
        return None
    tid = tax_id.strip().upper()
    if country == "IN":
        if not GSTIN_RE.match(tid):
            return "GSTIN must be 15 characters, e.g. 27AAPFU0939F1ZV"
        if state_code and tid[:2] != state_code:
            return f"GSTIN state prefix {tid[:2]} does not match state code {state_code}"
    elif country == "US":
        if not EIN_RE.match(tid):
            return "EIN must look like 12-3456789"
    return None


# (code, name, type, subtype, system_key)
COA_US = [
    ("1000", "Cash on Hand", "asset", "bank", None),
    ("1010", "Checking Account", "asset", "bank", "bank"),
    ("1100", "Accounts Receivable", "asset", "receivable", "ar"),
    ("1200", "Inventory", "asset", "inventory", "inventory"),
    ("1300", "Prepaid Expenses", "asset", None, None),
    ("1500", "Equipment", "asset", "fixed", None),
    ("1510", "Accumulated Depreciation", "asset", "fixed", None),
    ("2000", "Accounts Payable", "liability", "payable", "ap"),
    ("2100", "Sales Tax Payable", "liability", "tax", "sales_tax_payable"),
    ("2200", "Payroll Liabilities", "liability", None, None),
    ("2300", "Credit Card", "liability", None, None),
    ("2500", "Loans Payable", "liability", "loan", None),
    ("3000", "Owner's Equity", "equity", None, "owner_equity"),
    ("3100", "Owner's Draw", "equity", None, None),
    ("3900", "Retained Earnings", "equity", None, "retained_earnings"),
    ("4000", "Sales Revenue", "income", None, "sales"),
    ("4100", "Service Revenue", "income", None, None),
    ("4900", "Other Income", "income", "other", None),
    ("5000", "Cost of Goods Sold", "expense", "cogs", "cogs"),
    ("5100", "Inventory Adjustments", "expense", "cogs", "inventory_adjustment"),
    ("6000", "Advertising & Marketing", "expense", None, None),
    ("6100", "Bank Fees", "expense", None, None),
    ("6200", "Insurance", "expense", None, None),
    ("6300", "Office Supplies", "expense", None, None),
    ("6400", "Professional Fees", "expense", None, None),
    ("6500", "Rent", "expense", None, None),
    ("6600", "Utilities", "expense", None, None),
    ("6700", "Wages & Salaries", "expense", None, None),
    ("6800", "Travel", "expense", None, None),
    ("6900", "Software & Subscriptions", "expense", None, None),
    ("6990", "Miscellaneous Expenses", "expense", None, "expenses"),
    ("7000", "Depreciation", "expense", None, None),
    ("7800", "Rounding Adjustments", "expense", "other", "round_off"),
    ("7900", "Foreign Exchange Gain/Loss", "expense", "other", "fx_gain_loss"),
]

COA_IN = [
    ("1000", "Cash in Hand", "asset", "bank", None),
    ("1010", "Bank Account", "asset", "bank", "bank"),
    ("1100", "Trade Receivables (Sundry Debtors)", "asset", "receivable", "ar"),
    ("1200", "Inventory (Stock-in-Trade)", "asset", "inventory", "inventory"),
    ("1300", "Input CGST", "asset", "tax", "input_cgst"),
    ("1310", "Input SGST/UTGST", "asset", "tax", "input_sgst"),
    ("1320", "Input IGST", "asset", "tax", "input_igst"),
    ("1400", "TDS Receivable", "asset", "tax", "tds_receivable"),
    ("1410", "TCS Receivable (Income Tax)", "asset", "tax", "tcs_receivable"),
    ("1420", "GST TCS Receivable (E-commerce)", "asset", "tax", "gst_tcs_receivable"),
    ("1500", "Property, Plant & Equipment", "asset", "fixed", None),
    ("1510", "Accumulated Depreciation", "asset", "fixed", None),
    ("2000", "Trade Payables (Sundry Creditors)", "liability", "payable", "ap"),
    ("2100", "Output CGST", "liability", "tax", "output_cgst"),
    ("2110", "Output SGST/UTGST", "liability", "tax", "output_sgst"),
    ("2120", "Output IGST", "liability", "tax", "output_igst"),
    ("2130", "GST Payable - Reverse Charge", "liability", "tax", "rcm_payable"),
    ("2200", "TDS Payable", "liability", "tax", "tds_payable"),
    ("2210", "TCS Payable", "liability", "tax", "tcs_payable"),
    ("2300", "Short-term Borrowings", "liability", "loan", None),
    ("3000", "Capital Account", "equity", None, "owner_equity"),
    ("3100", "Drawings", "equity", None, None),
    ("3900", "Reserves & Surplus", "equity", None, "retained_earnings"),
    ("4000", "Revenue from Operations - Sales", "income", None, "sales"),
    ("4100", "Revenue from Services", "income", None, None),
    ("4900", "Other Income", "income", "other", None),
    ("5000", "Purchases / Cost of Materials", "expense", "cogs", "cogs"),
    ("5100", "Inventory Adjustments", "expense", "cogs", "inventory_adjustment"),
    ("6000", "Salaries & Wages", "expense", None, None),
    ("6100", "Rent", "expense", None, None),
    ("6200", "Electricity", "expense", None, None),
    ("6300", "Printing & Stationery", "expense", None, None),
    ("6400", "Professional Fees", "expense", None, None),
    ("6500", "Telephone & Internet", "expense", None, None),
    ("6600", "Travelling & Conveyance", "expense", None, None),
    ("6700", "Bank Charges", "expense", None, None),
    ("6800", "Depreciation", "expense", None, None),
    ("6900", "Repairs & Maintenance", "expense", None, None),
    ("6990", "Miscellaneous Expenses", "expense", None, "expenses"),
    ("7800", "Round Off", "expense", "other", "round_off"),
    ("7900", "Foreign Exchange Gain/Loss", "expense", "other", "fx_gain_loss"),
]

COA = {"US": COA_US, "IN": COA_IN}

# Default tax rates. GST slabs reflect the 2025 rationalisation (0/5/18/40); edit as law changes.
DEFAULT_TAX_RATES = {
    "US": [("Sales Tax (set your rate)", "sales_tax", Decimal("0"))],
    "IN": [
        ("GST 0% (Nil/Exempt)", "gst", Decimal("0")),
        ("GST 5%", "gst", Decimal("5")),
        ("GST 18%", "gst", Decimal("18")),
        ("GST 40%", "gst", Decimal("40")),
    ],
}

TAX_KIND_FOR_COUNTRY = {"US": "sales_tax", "IN": "gst"}

TDS_SECTIONS = {  # common sections; rates are defaults and editable per bill
    "194C": ("Contractors", Decimal("2")),
    "194J": ("Professional / technical fees", Decimal("10")),
    "194I": ("Rent", Decimal("10")),
    "194H": ("Commission / brokerage", Decimal("2")),
    "194Q": ("Purchase of goods", Decimal("0.1")),
}

# Income-tax TCS (s.206C). Rates are defaults, editable per document. 206C(1H) (sale of goods)
# was withdrawn from 1 April 2025, so it is not listed.
TCS_SECTIONS = {
    "206C(1)-scrap": ("Scrap", Decimal("1")),
    "206C(1)-timber": ("Timber / forest produce", Decimal("2.5")),
    "206C(1)-minerals": ("Coal, lignite, iron ore", Decimal("1")),
    "206C(1)-liquor": ("Alcoholic liquor for human consumption", Decimal("1")),
    "206C(1)-tendu": ("Tendu leaves", Decimal("5")),
    "206C(1F)": ("Motor vehicle or notified luxury goods above Rs 10 lakh", Decimal("1")),
}
