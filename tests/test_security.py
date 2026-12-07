"""Sign-in protection, password reset, two-step sign-in and document email."""
import re
import time

from app.services import email
from app.services.crypto import totp_at
from tests.conftest import make_org, signup


def login(client, password="password123", otp=None, email_="owner@example.com"):
    return client.post("/api/auth/login", json={"email": email_, "password": password, "otp": otp})


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def _body(msg):
    part = msg.get_body(("plain",)) or msg
    return part.get_content()


def test_login_rate_limit(client):
    signup(client)
    for _ in range(5):
        assert login(client, "wrong-password").status_code == 401
    r = login(client)  # even the right password is refused while locked out
    assert r.status_code == 429


def test_password_reset_flow_signs_out_old_sessions(client):
    old = signup(client)
    email.OUTBOX.clear()
    assert client.post("/api/auth/forgot", json={"email": "nobody@example.com"}).status_code == 200
    assert not email.OUTBOX  # unknown email: same answer, no message
    assert client.post("/api/auth/forgot", json={"email": "owner@example.com"}).status_code == 200
    token = re.search(r"token=([\w-]+)", _body(email.OUTBOX[-1])).group(1)
    assert client.post("/api/auth/reset", json={"token": token, "password": "brand-new-pass"}).status_code == 200
    assert client.post("/api/auth/reset", json={"token": token, "password": "again-new-pass"}).status_code == 400
    assert client.get("/api/auth/me", headers=auth(old)).status_code == 401
    assert login(client).status_code == 401
    assert login(client, "brand-new-pass").status_code == 200


def test_change_password_and_logout_all(client):
    old = signup(client)
    r = client.post("/api/auth/change-password", headers=auth(old),
                    json={"current_password": "wrong", "new_password": "another-pass"})
    assert r.status_code == 400
    r = client.post("/api/auth/change-password", headers=auth(old),
                    json={"current_password": "password123", "new_password": "another-pass"})
    new = r.json()["access_token"]
    assert client.get("/api/auth/me", headers=auth(old)).status_code == 401
    assert client.get("/api/auth/me", headers=auth(new)).status_code == 200
    client.post("/api/auth/logout-all", headers=auth(new))
    assert client.get("/api/auth/me", headers=auth(new)).status_code == 401


def test_two_step_sign_in(client):
    tok = signup(client)
    secret = client.post("/api/auth/2fa/setup", headers=auth(tok)).json()["secret"]
    step = int(time.time()) // 30
    r = client.post("/api/auth/2fa/enable", headers=auth(tok), json={"code": totp_at(secret, step)})
    assert r.status_code == 200, r.text
    codes = r.json()["recovery_codes"]
    assert login(client).json()["detail"] == "otp_required"
    # the code used to switch it on cannot be replayed
    assert login(client, otp=totp_at(secret, step)).status_code == 401
    r = login(client, otp=totp_at(secret, step + 1))
    assert r.status_code == 200 and r.json()["user"]["totp_enabled"]
    assert login(client, otp=totp_at(secret, step + 1)).status_code == 401  # replay
    assert login(client, otp=codes[0]).status_code == 200  # recovery code works once
    assert login(client, otp=codes[0]).status_code == 401
    tok = login(client, otp=codes[1]).json()["access_token"]
    assert client.post("/api/auth/2fa/disable", headers=auth(tok), json={"password": "password123"}).status_code == 200
    assert login(client).status_code == 200


def test_email_invoice_to_customer(us):
    c = us.ok("post", "/contacts", {"kind": "customer", "name": "Acme", "country": "US", "state_code": "CA",
                                    "email": "ap@acme-corp.com"})["id"]
    inv = us.ok("post", "/invoices?post=true", {"contact_id": c, "issue_date": "2026-02-01",
                                                 "lines": [{"description": "Design work", "unit_price": "1200"}]})
    email.OUTBOX.clear()
    r = us.ok("post", f"/invoices/{inv['id']}/email", {})
    assert r["sent_to"] == "ap@acme-corp.com"
    msg = email.OUTBOX[-1]
    assert msg["To"] == "ap@acme-corp.com" and inv["number"] in msg["Subject"]
    assert "1,200.00" in _body(msg)
    assert us.ok("get", f"/invoices/{inv['id']}")["emailed_at"]


def test_other_user_cannot_use_org(client):
    a = make_org(client)
    tok = signup(client, "intruder@example.com")
    assert client.get(f"/api/orgs/{a.org}/accounts", headers=auth(tok)).status_code in (403, 404)
