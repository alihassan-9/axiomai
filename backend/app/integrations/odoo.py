"""Odoo: vendors and confirmed purchase orders, read with the customer's own API key.

Uses Odoo's JSON-RPC endpoint (``/jsonrpc``), available from Odoo 14 to 19. The API
key replaces the password (Preferences > Account Security > New API Key). Odoo plans
to retire JSON-RPC in favour of its JSON-2 API in a later version; only ``_rpc`` would
change. Read-only: Axiom never writes to Odoo.
"""
from __future__ import annotations

from typing import Any

import httpx

from app.integrations.base import MAX_RECORDS, ConnectorError, json_of, new_client, public_base_url


class OdooConnector:
    provider = "odoo"

    def __init__(self, config: dict[str, Any], client: httpx.Client | None = None, check_url: bool = True):
        self.url = public_base_url(config.get("url", "")) if check_url else config.get("url", "").rstrip("/")
        self.database = (config.get("database") or "").strip()
        self.username = (config.get("username") or "").strip()
        self.api_key = (config.get("api_key") or "").strip()
        if not (self.database and self.username and self.api_key):
            raise ConnectorError("Enter the database name, the login email and an API key")
        self.client = client or new_client()
        self._uid: int | None = None
        self._id = 0

    def _rpc(self, service: str, method: str, *args: Any) -> Any:
        self._id += 1
        body = {"jsonrpc": "2.0", "method": "call", "params": {"service": service, "method": method, "args": list(args)},
                "id": self._id}
        try:
            response = self.client.post(f"{self.url}/jsonrpc", json=body)
        except httpx.HTTPError as exc:
            raise ConnectorError(f"Could not reach Odoo at {self.url}") from exc
        data = json_of(response, "Odoo")
        if data.get("error"):
            error = data["error"]
            message = (error.get("data") or {}).get("message") or error.get("message") or "unknown error"
            raise ConnectorError(f"Odoo: {str(message)[:300]}")
        return data.get("result")

    def _login(self) -> int:
        if self._uid is None:
            uid = self._rpc("common", "authenticate", self.database, self.username, self.api_key, {})
            if not isinstance(uid, int) or uid <= 0:
                raise ConnectorError("Odoo rejected the database, login or API key")
            self._uid = uid
        return self._uid

    def _call(self, model: str, method: str, args: list, kwargs: dict) -> Any:
        return self._rpc("object", "execute_kw", self.database, self._login(), self.api_key, model, method, args, kwargs)

    def test(self) -> dict[str, Any]:
        self._login()
        version = self._rpc("common", "version") or {}
        self._call("purchase.order", "search_count", [[]], {})  # fails early if Purchase is not installed or allowed
        return {"server_version": str(version.get("server_version", ""))}

    def vendors(self, limit: int = MAX_RECORDS) -> list[dict[str, Any]]:
        partners = self._call("res.partner", "search_read", [[["supplier_rank", ">", 0]]],
                              {"fields": ["name", "vat", "country_code", "active"], "limit": limit,
                               "context": {"active_test": False}}) or []
        ids = [p["id"] for p in partners]
        banks: dict[int, str] = {}
        if ids:
            for bank in self._call("res.partner.bank", "search_read", [[["partner_id", "in", ids]]],
                                   {"fields": ["partner_id", "acc_number"]}) or []:
                partner = bank.get("partner_id")
                if partner and partner[0] not in banks and bank.get("acc_number"):
                    banks[partner[0]] = bank["acc_number"]
        return [{"name": p.get("name") or "", "tax_id": p.get("vat") or "", "bank_account": banks.get(p["id"], ""),
                 "country": p.get("country_code") or "",
                 # An archived vendor should not be billing: invoices from it go to review.
                 "status": "approved" if p.get("active", True) else "blocked"} for p in partners]

    def purchase_orders(self, limit: int = MAX_RECORDS) -> list[dict[str, Any]]:
        orders = self._call("purchase.order", "search_read", [[["state", "in", ["purchase", "done"]]]],
                            {"fields": ["name", "partner_id", "currency_id", "date_order", "state"], "limit": limit,
                             "order": "date_order desc"}) or []
        ids = [o["id"] for o in orders]
        lines: dict[int, list[dict[str, Any]]] = {}
        if ids:
            for line in self._call("purchase.order.line", "search_read",
                                   [[["order_id", "in", ids], ["display_type", "=", False]]],
                                   {"fields": ["order_id", "name", "product_qty", "price_unit"]}) or []:
                lines.setdefault(line["order_id"][0], []).append({
                    "description": (line.get("name") or "").split("\n")[0][:255],
                    "quantity": line.get("product_qty"), "unit_price": line.get("price_unit")})
        return [{"po_number": o.get("name") or "", "vendor_name": (o.get("partner_id") or [None, ""])[1] or "",
                 "currency": (o.get("currency_id") or [None, ""])[1] or "",
                 "order_date": (o.get("date_order") or "")[:10],
                 "status": "open" if o.get("state") == "purchase" else "closed",
                 "lines": lines.get(o["id"], [])} for o in orders]
