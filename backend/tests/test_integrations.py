"""Accounting connectors (Odoo, Zoho Books) against simulated servers, and their safety rules."""
import json
from urllib.parse import parse_qs

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations import base
from app.integrations.base import ConnectorError, public_base_url
from app.integrations.odoo import OdooConnector
from app.integrations.zoho_books import ZohoBooksConnector
from app.models import AuditLog, Integration, PurchaseOrder, Vendor
from tests.test_integration import _client, _close_clients, env, headers  # noqa: F401

ODOO = {"url": "https://acme.odoo.com", "database": "acme", "username": "ap@acme.com", "api_key": "odoo-key-123"}


def odoo_server(request: httpx.Request) -> httpx.Response:
    params = json.loads(request.content)["params"]
    service, method, args = params["service"], params["method"], params["args"]
    if service == "common" and method == "authenticate":
        return httpx.Response(200, json={"result": 7 if args[2] == "odoo-key-123" else False})
    if service == "common" and method == "version":
        return httpx.Response(200, json={"result": {"server_version": "18.0"}})
    model, call = args[3], args[4]
    data = {
        ("purchase.order", "search_count"): 1,
        ("res.partner", "search_read"): [
            {"id": 1, "name": "Apex Industrial Parts", "vat": "NTN-123", "country_code": "PK", "active": True},
            {"id": 2, "name": "Old Supplier", "vat": False, "country_code": False, "active": False}],
        ("res.partner.bank", "search_read"): [{"partner_id": [1, "Apex"], "acc_number": "PK36SCBL0000001123456702"}],
        ("purchase.order", "search_read"): [
            {"id": 10, "name": "P00042", "partner_id": [1, "Apex Industrial Parts"], "currency_id": [2, "PKR"],
             "date_order": "2026-11-20 09:30:00", "state": "purchase"},
            {"id": 11, "name": "P00043", "partner_id": [1, "Apex Industrial Parts"], "currency_id": [2, "PKR"],
             "date_order": "2026-11-21 09:30:00", "state": "done"}],
        ("purchase.order.line", "search_read"): [
            {"order_id": [10, "P00042"], "name": "Steel brackets\nbox of 50", "product_qty": 8, "price_unit": 30.0}],
    }[(model, call)]
    return httpx.Response(200, json={"result": data})


def zoho_server(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/oauth/v2/token":
        form = parse_qs(request.content.decode())
        if form["grant_type"] == ["authorization_code"]:
            if form["code"] != ["1000.good-code"]:
                return httpx.Response(200, json={"error": "invalid_code"})
            return httpx.Response(200, json={"access_token": "at-1", "refresh_token": "rt-1"})
        return httpx.Response(200, json={"access_token": "at-2"})
    assert request.headers["authorization"].startswith("Zoho-oauthtoken ")
    if path.endswith("/organizations"):
        return httpx.Response(200, json={"code": 0, "organizations": [{"organization_id": "900", "name": "Acme Trading"}]})
    if path.endswith("/contacts"):
        return httpx.Response(200, json={"code": 0, "page_context": {"has_more_page": False}, "contacts": [
            {"contact_name": "Gulf Office Supplies", "currency_code": "AED", "status": "active", "tax_reg_no": "TRN-9"}]})
    if path.endswith("/purchaseorders"):
        return httpx.Response(200, json={"code": 0, "page_context": {"has_more_page": False}, "purchaseorders": [
            {"purchaseorder_id": "p1", "purchaseorder_number": "PO-00001", "status": "open"},
            {"purchaseorder_id": "p2", "purchaseorder_number": "PO-00002", "status": "draft"}]})
    if path.endswith("/purchaseorders/p1"):
        return httpx.Response(200, json={"code": 0, "purchaseorder": {
            "purchaseorder_number": "PO-00001", "vendor_name": "Gulf Office Supplies", "currency_code": "AED",
            "date": "2026-11-02", "line_items": [{"name": "A4 paper", "quantity": 40, "rate": 18.5}]}})
    return httpx.Response(404)


@pytest.fixture
def mocked(monkeypatch):
    def route(request: httpx.Request) -> httpx.Response:
        return odoo_server(request) if "odoo" in request.url.host else zoho_server(request)

    monkeypatch.setattr(base, "new_client", lambda: httpx.Client(transport=httpx.MockTransport(route)))
    monkeypatch.setattr("app.integrations.odoo.new_client", base.new_client)
    monkeypatch.setattr("app.integrations.zoho_books.new_client", base.new_client)


# --- connectors -------------------------------------------------------------------------
def test_odoo_reads_vendors_and_confirmed_purchase_orders(mocked):
    odoo = OdooConnector(ODOO, check_url=False)
    assert odoo.test() == {"server_version": "18.0"}
    vendors = odoo.vendors()
    assert vendors[0] == {"name": "Apex Industrial Parts", "tax_id": "NTN-123",
                          "bank_account": "PK36SCBL0000001123456702", "country": "PK", "status": "approved"}
    assert vendors[1]["status"] == "blocked"  # archived in Odoo: should not be billing
    pos = odoo.purchase_orders()
    assert pos[0] == {"po_number": "P00042", "vendor_name": "Apex Industrial Parts", "currency": "PKR",
                      "order_date": "2026-11-20", "status": "open",
                      "lines": [{"description": "Steel brackets", "quantity": 8, "unit_price": 30.0}]}
    assert pos[1]["status"] == "closed" and pos[1]["lines"] == []


def test_odoo_wrong_key_is_a_clear_error(mocked):
    with pytest.raises(ConnectorError, match="rejected the database, login or API key"):
        OdooConnector({**ODOO, "api_key": "wrong"}, check_url=False).test()


def test_zoho_exchanges_the_code_once_and_reads_data(mocked):
    zoho = ZohoBooksConnector({"region": "com", "client_id": "1000.CID", "client_secret": "secret"})
    zoho.exchange_code("1000.good-code")
    assert zoho.refresh_token == "rt-1"
    assert zoho.test() == {"organization": "Acme Trading", "organization_id": "900"}
    assert zoho.vendors()[0]["tax_id"] == "TRN-9"
    pos = zoho.purchase_orders()
    assert [p["po_number"] for p in pos] == ["PO-00001"]  # drafts are not purchase orders yet
    assert pos[0]["lines"] == [{"description": "A4 paper", "quantity": 40, "unit_price": 18.5}]
    with pytest.raises(ConnectorError, match="invalid_code"):
        ZohoBooksConnector({"region": "com", "client_id": "1000.CID", "client_secret": "s"}).exchange_code("bad")


# --- safety -------------------------------------------------------------------------------
@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "192.168.1.20", "::1"])
def test_private_network_addresses_are_refused(monkeypatch, address):
    monkeypatch.setattr(settings, "environment", "production")
    fake_dns = lambda host, port: [(None, None, None, None, (address, port))]  # noqa: E731
    with pytest.raises(ConnectorError, match="private network"):
        public_base_url("https://looks-public.example.com", resolve=fake_dns)


def test_only_https_and_no_credentials_in_the_address(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    public = lambda host, port: [(None, None, None, None, ("93.184.216.34", port))]  # noqa: E731
    assert public_base_url("https://acme.odoo.com/odoo/web?x=1", resolve=public) == "https://acme.odoo.com"
    with pytest.raises(ConnectorError, match="https"):
        public_base_url("http://acme.odoo.com", resolve=public)
    with pytest.raises(ConnectorError, match="credentials"):
        public_base_url("https://user:pass@acme.odoo.com", resolve=public)


def test_redirects_are_never_followed(monkeypatch):
    def redirect(request):
        return httpx.Response(302, headers={"location": "http://169.254.169.254/"})
    client = httpx.Client(transport=httpx.MockTransport(redirect), follow_redirects=False)
    with pytest.raises(ConnectorError, match="redirected"):
        OdooConnector(ODOO, client=client, check_url=False).test()


# --- end to end through the API ---------------------------------------------------------------
def test_connect_sync_and_disconnect_odoo(mocked, env):  # noqa: F811
    client = _client()
    admin = headers("admin", "admin")
    bad = client.put("/api/v1/integrations/odoo", headers=admin, json={**ODOO, "api_key": "wrong"})
    assert bad.status_code == 400 and "rejected" in bad.json()["detail"]
    ok = client.put("/api/v1/integrations/odoo", headers=admin, json=ODOO)
    assert ok.status_code == 200 and ok.json()["test"]["server_version"] == "18.0"
    listed = client.get("/api/v1/integrations", headers=admin).json()
    odoo = next(i for i in listed if i["provider"] == "odoo")
    assert odoo["settings"] == {"url": "https://acme.odoo.com", "database": "acme", "username": "ap@acme.com"}
    assert "odoo-key-123" not in json.dumps(listed)  # the key is never sent back

    result = client.post("/api/v1/integrations/odoo/sync", headers=admin).json()
    assert result["vendors"] == {"created": 2, "updated": 0}
    assert result["purchase-orders"] == {"created": 1, "updated": 0}
    assert result["skipped_invalid"] == 1  # P00043 has no lines: skipped and reported, not fatal
    with Session(env) as db:
        assert db.execute(select(Vendor.bank_account).where(Vendor.name == "Apex Industrial Parts")).scalar_one() \
            == "PK36SCBL0000001123456702"
        assert db.execute(select(PurchaseOrder.po_number)).scalar_one() == "P00042"
        stored = db.execute(select(Integration)).scalar_one()
        assert stored.config["api_key"] == "odoo-key-123"  # decrypted in the app only
        actions = db.execute(select(AuditLog.action)).scalars().all()
        assert {"integration.connect", "integration.sync"} <= set(actions)

    assert client.post("/api/v1/integrations/odoo/sync", headers=headers("analyst", "analyst")).status_code == 403
    assert client.delete("/api/v1/integrations/odoo", headers=admin).status_code == 204
    with Session(env) as db:
        assert db.execute(select(Integration)).first() is None  # credentials erased


def test_connector_credentials_are_encrypted_at_rest(mocked, env, monkeypatch):  # noqa: F811
    from cryptography.fernet import Fernet
    monkeypatch.setattr(settings, "data_encryption_keys", Fernet.generate_key().decode())
    client = _client()
    assert client.put("/api/v1/integrations/odoo", headers=headers("admin", "admin"), json=ODOO).status_code == 200
    with env.connect() as conn:
        raw = conn.exec_driver_sql("SELECT config FROM integrations").scalar_one()
    assert "odoo-key-123" not in raw
