"""CSV import of vendors, purchase orders, receipts and the staff register."""
from sqlalchemy.orm import Session

from app.models import AuditLog, Employee, GoodsReceipt, PurchaseOrder, Vendor
from tests.test_integration import _client, _close_clients, env, headers  # noqa: F401


def _post(client, kind: str, text: str, role: str = "analyst", dry_run: bool = False):
    return client.post(f"/api/v1/finance/import/{kind}{'?dry_run=true' if dry_run else ''}",
                       headers=headers(role, role), files={"file": (f"{kind}.csv", text.encode("utf-8"), "text/csv")})


def test_vendors_import_with_everyday_column_names_and_update_on_reimport(env):
    client = _client()
    first = _post(client, "vendors", "Vendor,NTN,IBAN,Country,Currency,Status\n"
                                     "Apex Industrial Parts,98-7654321,PK36SCBL0000001123456702,pk,usd,Approved\n"
                                     "Northwind Office Supplies,12-3456789,111222333,US,USD,approved\n")
    assert first.status_code == 200, first.text
    assert (first.json()["created"], first.json()["updated"]) == (2, 0)
    again = _post(client, "vendors", "name,bank_account\nApex Industrial Parts (Pvt) Ltd,PK99NEWBANK0000000000001\n")
    assert (again.json()["created"], again.json()["updated"]) == (0, 1)  # matched by name, not duplicated
    assert again.json()["vendor_bank_changes"] == [{"vendor": "Apex Industrial Parts", "before": "****6702",
                                                    "after": "****0001"}]
    with Session(env) as db:
        apex = db.query(Vendor).filter_by(normalized_name="apex industrial parts").one()
        assert apex.bank_account == "PK99NEWBANK0000000000001" and apex.tax_id == "98-7654321"  # blank keeps value
        assert apex.country == "PK" and db.query(Vendor).count() == 2
        logged = db.query(AuditLog).filter_by(action="import.vendors").order_by(AuditLog.seq).all()
        assert logged[-1].detail["vendor_bank_changes"][0]["after"] == "****0001"


def test_an_invalid_row_imports_nothing_and_names_the_row(env):
    client = _client()
    bad = _post(client, "vendors", "name,status\nGood Co,approved\n,approved\nOther Co,maybe\n")
    assert bad.status_code == 422
    problems = bad.json()["detail"]["problems"]
    assert any(p.startswith("row 3: name") for p in problems) and any(p.startswith("row 4: status") for p in problems)
    with Session(env) as db:
        assert db.query(Vendor).count() == 0


def test_purchase_order_lines_are_grouped_and_receipts_are_not_doubled(env):
    client = _client()
    pos = ("PO No,Supplier,Currency,Order Date,Item,Qty,Rate\n"
           "PO-7781,Apex Industrial Parts,USD,2026-06-01,Steel brackets,8,30\n"
           "PO-7781,Apex Industrial Parts,USD,2026-06-01,Bolts,\"1,000\",0.05\n"
           "PO-7790,Northwind,USD,2026-06-02,Paper,10,4.5\n")
    assert _post(client, "purchase-orders", pos, dry_run=True).json() == {
        "created": 0, "updated": 0, "skipped": 0, "checked": 2, "dry_run": True}
    with Session(env) as db:
        assert db.query(PurchaseOrder).count() == 0  # dry run saved nothing
    assert _post(client, "purchase-orders", pos).json()["created"] == 2
    receipts = "po_number,GRN,received_date,description,quantity\nPO-7781,GRN-1,2026-06-05,Steel brackets,8\n"
    assert _post(client, "receipts", receipts).json()["created"] == 1
    assert _post(client, "receipts", receipts).json()["skipped"] == 1
    with Session(env) as db:
        po = db.query(PurchaseOrder).filter_by(po_number="PO-7781").one()
        assert [line["quantity"] for line in po.lines] == [8, 1000]
        assert db.query(GoodsReceipt).count() == 1


def test_staff_register_import_is_admin_only_and_masked_in_the_log(env):
    client = _client()
    csv_text = "Full Name,Staff ID,CNIC,IBAN,Active\nAli Hassan,E-104,35202-1234567-1,PK36SCBL0000001123456702,yes\n"
    assert _post(client, "employees", csv_text).status_code == 403
    assert _post(client, "employees", csv_text, role="admin").json()["created"] == 1
    assert _post(client, "employees", csv_text.replace(",yes", ",left"), role="admin").json()["updated"] == 1
    with Session(env) as db:
        person = db.query(Employee).one()
        assert person.active is False and person.bank_account == "PK36SCBL0000001123456702"
        assert "PK36" not in str([e.detail for e in db.query(AuditLog).all()])


def test_unreadable_or_empty_files_are_refused(env):
    client = _client()
    assert _post(client, "vendors", "").status_code == 422
    assert _post(client, "vendors", "name\n").status_code == 422
