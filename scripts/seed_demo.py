"""Fill a TEST copy of Ledger with made-up businesses, users and transactions for outside testers.

    python scripts/seed_demo.py https://your-test-copy.onrender.com

Needs only Python 3.9+ (no packages). It creates two businesses that belong to different people,
which is what a security tester needs to check that one business can never see another's data:

  A  "Demo Traders India"  (India, Maharashtra)  owner / accountant / viewer
  B  "Demo Supplies US"    (US, California)      owner / accountant / viewer

All six users get the same password, printed at the end. Owner A also gets two-step sign-in, and
its secret and recovery codes are printed so the tester can add it to an authenticator app.
Never run this against a copy that holds real data.
"""
import base64
import hashlib
import hmac
import json
import secrets
import struct
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

DOMAIN = "example.com"  # reserved for documentation: these addresses can never receive mail


class Api:
    def __init__(self, base):
        self.base = base.rstrip("/") + "/api"
        self.token, self.org = None, None

    def call(self, method, path, body=None, org=True):
        url = self.base + (f"/orgs/{self.org}" if org and self.org else "") + path
        req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            sys.exit(f"{method} {path} failed ({e.code}): {e.read().decode()[:300]}")

    def signup(self, name, email, password):
        try:
            r = self.call("POST", "/auth/register", {"name": name, "email": email, "password": password}, org=False)
        except SystemExit:
            sys.exit(f"Could not create {email}. Was this script already run on this copy? Use a fresh database.")
        self.token = r["access_token"]
        return self


def totp(secret):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    h = hmac.new(key, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
    o = h[-1] & 15
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def business(base, password, tag, name, country, state, tax_id):
    users = {role: f"{tag}.{role}@{DOMAIN}" for role in ("owner", "accountant", "viewer")}
    owner = Api(base).signup(f"{name} owner", users["owner"], password)
    for role in ("accountant", "viewer"):
        Api(base).signup(f"{name} {role}", users[role], password)
    owner.org = owner.call("POST", "/orgs", {"name": name, "country": country, "state_code": state,
                                             "tax_id": tax_id}, org=False)["id"]
    owner.call("PATCH", "", {"city": "Pune" if country == "IN" else "San Jose",
                             "postal_code": "411001" if country == "IN" else "95110",
                             "address": "1 Demo Street"})
    for role in ("accountant", "viewer"):
        owner.call("POST", "/members", {"email": users[role], "role": role})
    return owner, users


def contact(api, name, kind, country, state, tax_id=None):
    return api.call("POST", "/contacts", {"name": name, "kind": kind, "country": country, "state_code": state,
                                          "tax_id": tax_id, "city": "Demo City", "postal_code": "411001" if country == "IN" else "10001",
                                          "email": f"{name.lower().replace(' ', '.')}@{DOMAIN}"})["id"]


def rate(api, percent):
    return next(t["id"] for t in api.call("GET", "/tax-rates") if float(t["rate"]) == percent)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    base = sys.argv[1]
    password = sys.argv[2] if len(sys.argv) > 2 else "Demo-" + secrets.token_urlsafe(9)
    today = date.today()
    d = lambda days: (today - timedelta(days=days)).isoformat()  # noqa: E731

    # ---- A: India
    a, users_a = business(base, password, "a", "Demo Traders India", "IN", "27", "27AAPFU0939F1ZV")
    pune = contact(a, "Pune Retail", "customer", "IN", "27", "27AABCU9603R1ZM")
    delhi = contact(a, "Delhi Wholesale", "customer", "IN", "07", "07AAACR5055K1Z5")
    walkin = contact(a, "Walk-in Customer", "customer", "IN", "27")
    supplier = contact(a, "Mumbai Components", "vendor", "IN", "27", "27AAACR5055K1Z5")
    lawyer = contact(a, "City Advocates", "vendor", "IN", "27")
    g18 = rate(a, 18)
    item = a.call("POST", "/items", {"name": "LED Monitor 24in", "kind": "inventory", "sku": "MON-24", "unit": "pcs",
                                     "hsn_sac": "8528", "sale_price": "12000", "purchase_price": "9000", "tax_rate_id": g18})["id"]
    a.call("POST", f"/items/{item}/adjust", {"qty_change": "20", "unit_cost": "9000", "reason": "Opening stock", "date": d(40)})
    line = lambda desc, price, **kw: {"description": desc, "unit_price": price, "tax_rate_id": g18, **kw}  # noqa: E731
    inv1 = a.call("POST", "/invoices?post=true", {"contact_id": pune, "issue_date": d(30),
                                                  "lines": [{"item_id": item, "description": "LED Monitor 24in", "hsn_sac": "8528",
                                                             "quantity": "6", "unit_price": "12000", "tax_rate_id": g18}]})
    a.call("POST", f"/invoices/{inv1['id']}/payments", {"date": d(20), "amount": "50000"})  # part paid
    a.call("POST", "/invoices?post=true", {"contact_id": delhi, "issue_date": d(15),            # inter-state: IGST
                                           "lines": [line("Installation service", "25000", hsn_sac="998713")]})
    a.call("POST", "/invoices?post=true", {"contact_id": walkin, "issue_date": d(5),
                                           "lines": [line("Cable kit", "1500", hsn_sac="8544")]})
    a.call("POST", "/invoices?post=true", {"contact_id": pune, "issue_date": d(3), "tcs_section": "206C(1)-scrap",  # TCS
                                           "tcs_rate": "1", "lines": [line("Copper scrap", "100000", hsn_sac="7404")]})
    a.call("POST", "/quotes?post=true", {"contact_id": delhi, "issue_date": d(2), "lines": [line("Annual maintenance", "30000")]})
    bill = a.call("POST", "/bills?post=true", {"contact_id": supplier, "issue_date": d(25), "tds_section": "194C", "tds_rate": "2",
                                               "lines": [line("Assembly work", "40000", hsn_sac="998898")]})
    a.call("POST", f"/bills/{bill['id']}/payments", {"date": d(10), "amount": bill["amount_due"]})
    a.call("POST", "/bills?post=true", {"contact_id": lawyer, "issue_date": d(12), "reverse_charge": True,  # reverse charge
                                        "lines": [line("Legal fees", "10000", hsn_sac="998212")]})

    # two-step sign-in for owner A
    setup = a.call("POST", "/auth/2fa/setup", org=False)
    codes = a.call("POST", "/auth/2fa/enable", {"code": totp(setup["secret"])}, org=False)["recovery_codes"]

    # ---- B: US
    b, users_b = business(base, password, "b", "Demo Supplies US", "US", "CA", "12-3456789")
    acme = contact(b, "Acme Corp", "customer", "US", "CA")
    designer = contact(b, "Jane Designer", "vendor", "US", "NY", "98-7654321")
    tax = b.call("POST", "/tax-rates", {"name": "San Jose sales tax", "rate": "9.375"})["id"]
    inv = b.call("POST", "/invoices?post=true", {"contact_id": acme, "issue_date": d(20),
                                                 "lines": [{"description": "Office chairs", "quantity": "10", "unit_price": "180", "tax_rate_id": tax}]})
    b.call("POST", f"/invoices/{inv['id']}/payments", {"date": d(8), "amount": inv["amount_due"]})
    b.call("POST", "/bills?post=true", {"contact_id": designer, "issue_date": d(18), "lines": [{"description": "Logo design", "unit_price": "1200"}]})

    print(f"""
Demo data created on {base}

Password for all six users: {password}

  Business A  Demo Traders India : {users_a['owner']} (owner, two-step sign-in ON)
                                   {users_a['accountant']} (accountant), {users_a['viewer']} (viewer)
  Business B  Demo Supplies US   : {users_b['owner']} (owner), {users_b['accountant']} (accountant), {users_b['viewer']} (viewer)

Owner A authenticator secret: {setup['secret']}
Owner A recovery codes      : {', '.join(codes)}

Keep these private and share them with the tester through a separate channel.
""")


if __name__ == "__main__":
    main()
