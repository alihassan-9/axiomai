"""Zoho Books: vendors and purchase orders, through a Self Client the customer creates.

Setup (customer): api-console.zoho.<region> > Add Client > Self Client > Generate Code
with scope ``ZohoBooks.contacts.READ,ZohoBooks.purchaseorders.READ,ZohoBooks.settings.READ``,
then paste the client ID, client secret and the code into Axiom within its validity
period. Axiom exchanges the code once for a refresh token and keeps only that
(encrypted). Read-only: Axiom never writes to Zoho Books.
"""
from __future__ import annotations

from typing import Any

import httpx

from app.integrations.base import MAX_RECORDS, ConnectorError, json_of, new_client

# Zoho data centres: (accounts server, API server).
REGIONS: dict[str, tuple[str, str]] = {
    "com": ("https://accounts.zoho.com", "https://www.zohoapis.com"),
    "eu": ("https://accounts.zoho.eu", "https://www.zohoapis.eu"),
    "in": ("https://accounts.zoho.in", "https://www.zohoapis.in"),
    "com.au": ("https://accounts.zoho.com.au", "https://www.zohoapis.com.au"),
    "jp": ("https://accounts.zoho.jp", "https://www.zohoapis.jp"),
    "ca": ("https://accounts.zohocloud.ca", "https://www.zohoapis.ca"),
    "sa": ("https://accounts.zoho.sa", "https://www.zohoapis.sa"),
    "uk": ("https://accounts.zoho.uk", "https://www.zohoapis.uk"),
}
SCOPES = "ZohoBooks.contacts.READ,ZohoBooks.purchaseorders.READ,ZohoBooks.settings.READ"
MAX_PO_DETAILS = 300  # line items need one request per PO; the most recent ones are read
_PO_STATUS = {"open": "open", "issued": "open", "partially_billed": "open", "billed": "closed", "closed": "closed",
              "cancelled": "cancelled"}


class ZohoBooksConnector:
    provider = "zoho_books"

    def __init__(self, config: dict[str, Any], client: httpx.Client | None = None):
        region = config.get("region", "com")
        if region not in REGIONS:
            raise ConnectorError(f"Unknown Zoho region {region!r}")
        self.accounts, self.api = REGIONS[region]
        self.client_id = (config.get("client_id") or "").strip()
        self.client_secret = (config.get("client_secret") or "").strip()
        self.refresh_token = (config.get("refresh_token") or "").strip()
        self.organization_id = str(config.get("organization_id") or "").strip()
        if not (self.client_id and self.client_secret):
            raise ConnectorError("Enter the client ID and client secret of your Zoho Self Client")
        self.client = client or new_client()
        self._token = ""

    # --- auth ---------------------------------------------------------------------------
    def _token_request(self, params: dict[str, str]) -> dict[str, Any]:
        try:
            response = self.client.post(f"{self.accounts}/oauth/v2/token", data={
                "client_id": self.client_id, "client_secret": self.client_secret, **params})
        except httpx.HTTPError as exc:
            raise ConnectorError("Could not reach Zoho's sign-in server") from exc
        data = json_of(response, "Zoho")
        if data.get("error"):
            raise ConnectorError(f"Zoho refused the request: {str(data['error'])[:120]}. Check the region, client "
                                 f"ID and secret, and generate a new code if it expired")
        return data

    def exchange_code(self, code: str) -> None:
        data = self._token_request({"grant_type": "authorization_code", "code": code.strip()})
        if not data.get("refresh_token"):
            raise ConnectorError("Zoho did not return a refresh token; generate a new code and try again")
        self.refresh_token = data["refresh_token"]
        self._token = data.get("access_token", "")

    def _access_token(self) -> str:
        if not self._token:
            if not self.refresh_token:
                raise ConnectorError("Not connected yet: paste a code generated in the Zoho API console")
            self._token = self._token_request({"grant_type": "refresh_token",
                                               "refresh_token": self.refresh_token}).get("access_token", "")
            if not self._token:
                raise ConnectorError("Zoho did not return an access token")
        return self._token

    def _get(self, path: str, **params: Any) -> dict[str, Any]:
        if self.organization_id:
            params.setdefault("organization_id", self.organization_id)
        try:
            response = self.client.get(f"{self.api}/books/v3/{path}", params=params,
                                       headers={"Authorization": f"Zoho-oauthtoken {self._access_token()}"})
        except httpx.HTTPError as exc:
            raise ConnectorError("Could not reach Zoho Books") from exc
        data = json_of(response, "Zoho Books")
        if data.get("code") not in (0, None):
            raise ConnectorError(f"Zoho Books: {str(data.get('message', 'error'))[:200]}")
        return data

    # --- data ---------------------------------------------------------------------------
    def test(self) -> dict[str, Any]:
        organizations = self._get("organizations").get("organizations") or []
        if not self.organization_id:
            if len(organizations) != 1:
                raise ConnectorError("This Zoho account has several organisations: enter the organisation ID")
            self.organization_id = str(organizations[0].get("organization_id", ""))
        names = [o.get("name") for o in organizations if str(o.get("organization_id")) == self.organization_id]
        if not names:
            raise ConnectorError("That organisation ID is not in this Zoho account")
        return {"organization": names[0], "organization_id": self.organization_id}

    def _pages(self, path: str, key: str, limit: int, **params: Any) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        page = 1
        while len(rows) < limit:
            data = self._get(path, page=page, per_page=200, **params)
            rows += data.get(key) or []
            if not (data.get("page_context") or {}).get("has_more_page"):
                break
            page += 1
        return rows[:limit]

    def vendors(self, limit: int = MAX_RECORDS) -> list[dict[str, Any]]:
        contacts = self._pages("contacts", "contacts", limit, contact_type="vendor")
        return [{"name": c.get("contact_name") or "", "currency": c.get("currency_code") or "",
                 "tax_id": c.get("tax_reg_no") or c.get("gst_no") or c.get("vat_reg_no") or "",
                 "status": "approved" if c.get("status", "active") == "active" else "blocked"} for c in contacts]

    def purchase_orders(self, limit: int = MAX_PO_DETAILS) -> list[dict[str, Any]]:
        listed = [p for p in self._pages("purchaseorders", "purchaseorders", MAX_RECORDS,
                                         sort_column="date", sort_order="D")
                  if p.get("status") in _PO_STATUS][:min(limit, MAX_PO_DETAILS)]
        orders = []
        for summary in listed:
            po = self._get(f"purchaseorders/{summary['purchaseorder_id']}").get("purchaseorder") or {}
            orders.append({
                "po_number": po.get("purchaseorder_number") or summary.get("purchaseorder_number") or "",
                "vendor_name": po.get("vendor_name") or "", "currency": po.get("currency_code") or "",
                "order_date": (po.get("date") or "")[:10], "status": _PO_STATUS.get(summary.get("status"), "open"),
                "lines": [{"description": (li.get("name") or li.get("description") or "")[:255],
                           "quantity": li.get("quantity"), "unit_price": li.get("rate")}
                          for li in po.get("line_items") or []]})
        return orders
