import pytest
from fastapi.testclient import TestClient

from main import app
from database import SessionLocal, init_db
from models import Product, Invoice, InvoiceItem, StockMovement
from services.pricing import calculate_labour_charge, calculate_totals


@pytest.fixture(scope="module")
def client():
    init_db()
    with TestClient(app) as c:
        c.cookies.set("sb_access_token", "local-dev-session-token-admin")
        yield c


@pytest.fixture
def temp_service_spare():
    init_db()
    db = SessionLocal()
    part_no = "TEST-LAB-SP1"
    existing = db.query(Product).filter(Product.part_no == part_no).first()
    if existing:
        db.delete(existing)
        db.commit()

    prod = Product(
        part_no=part_no,
        name="Test Brake Cable",
        hsn="8714",
        cost_price=500.0,   # Customer selling price @ 80% = ₹900.00
        gst_percent=18.0,
        category="Spare Parts",
        stock_qty=10,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    created_invoices = []
    yield prod, created_invoices

    db2 = SessionLocal()
    for inv_no in created_invoices:
        inv = db2.query(Invoice).filter(Invoice.invoice_no == inv_no).first()
        if inv:
            db2.delete(inv)
        db2.query(StockMovement).filter(StockMovement.ref == inv_no).delete()
    p = db2.query(Product).filter(Product.part_no == part_no).first()
    if p:
        db2.delete(p)
    db2.commit()
    db2.close()
    db.close()


# ---------------- Pricing Unit Tests ----------------

def test_calculate_labour_charge_gst_and_non_gst():
    gst = calculate_labour_charge(500.0, is_gst_bill=True)
    assert gst["labour_charge"] == 500.0
    assert gst["labour_gst_percent"] == 18.0
    assert gst["labour_gst_amount"] == 90.0
    assert gst["labour_total"] == 590.0

    non_gst = calculate_labour_charge(500.0, is_gst_bill=False)
    assert non_gst["labour_charge"] == 500.0
    assert non_gst["labour_gst_percent"] == 0.0
    assert non_gst["labour_gst_amount"] == 0.0
    assert non_gst["labour_total"] == 500.0

    zero = calculate_labour_charge(0.0, is_gst_bill=True)
    assert zero["labour_charge"] == 0.0
    assert zero["labour_gst_amount"] == 0.0
    assert zero["labour_total"] == 0.0


def test_calculate_totals_no_double_counting():
    items = [{"subtotal": 2500.0, "gst_amount": 450.0}]
    t1 = calculate_totals(items, labour_charge=500.0, is_gst_bill=True)
    t2 = calculate_totals(items, labour_charge=500.0, is_gst_bill=True)
    assert t1 == t2
    assert t1["items_base_total"] == 2500.0
    assert t1["labour_charge"] == 500.0
    assert t1["labour_gst_amount"] == 90.0
    assert t1["base_total"] == 3000.0
    assert t1["gst_amount"] == 540.0
    assert t1["grand_total"] == 3540.0

    # Without GST
    t_no_gst = calculate_totals([{"subtotal": 2500.0, "gst_amount": 0.0}], labour_charge=500.0, is_gst_bill=False)
    assert t_no_gst["base_total"] == 3000.0
    assert t_no_gst["gst_amount"] == 0.0
    assert t_no_gst["grand_total"] == 3000.0


def test_calculate_totals_decimal_and_labour_only():
    t = calculate_totals([], labour_charge=275.50, is_gst_bill=True)
    assert t["items_base_total"] == 0.0
    assert t["labour_charge"] == 275.50
    assert t["labour_gst_amount"] == 49.59
    assert t["base_total"] == 275.50
    assert t["gst_amount"] == 49.59
    assert t["grand_total"] == 325.09


# ---------------- UI Isolation Tests ----------------

def test_labour_section_only_on_service_bill(client):
    r_service = client.get("/service-bill")
    assert r_service.status_code == 200
    assert 'id="labour-charge"' in r_service.text
    assert 'id="labour-description"' in r_service.text
    assert "Labour Charge" in r_service.text

    r_spare = client.get("/spare-bill")
    assert r_spare.status_code == 200
    assert 'id="labour-charge"' not in r_spare.text

    r_vehicle = client.get("/vehicle-bill")
    assert r_vehicle.status_code == 200
    assert 'id="labour-charge"' not in r_vehicle.text


# ---------------- Calculate API Tests ----------------

def test_calculate_api_service_labour_scenarios(client):
    # 1. Labour only With GST
    r1 = client.post("/api/billing/calculate", json={
        "category": "Service",
        "gst_mode": "With GST (Tax Invoice)",
        "items": [],
        "labour_charge": 500.50,
        "labour_description": "Wiring Work",
    })
    assert r1.status_code == 200
    t1 = r1.json()["totals"]
    assert t1["labour_charge"] == 500.50
    assert t1["labour_gst_amount"] == 90.09
    assert t1["base_total"] == 500.50
    assert t1["gst_amount"] == 90.09
    assert t1["grand_total"] == 590.59

    # 2. Negative labour rejected
    r_neg = client.post("/api/billing/calculate", json={
        "category": "Service",
        "gst_mode": "With GST (Tax Invoice)",
        "items": [],
        "labour_charge": -100,
    })
    assert r_neg.status_code == 400

    # 3. Repeated recalculation is idempotent (never duplicated)
    payload = {
        "category": "Service",
        "gst_mode": "With GST (Tax Invoice)",
        "items": [{
            "part_no": "X1", "product_name": "Part", "cost_price": 500,
            "qty": 1, "gst_percent": 18, "category": "Spare Parts"
        }],
        "labour_charge": 300,
        "labour_description": "General Service",
    }
    first = client.post("/api/billing/calculate", json=payload).json()["totals"]
    second = client.post("/api/billing/calculate", json=payload).json()["totals"]
    assert first == second
    assert first["items_base_total"] == 900.0
    assert first["labour_charge"] == 300.0
    assert first["base_total"] == 1200.0
    assert first["gst_amount"] == 216.0  # 162 + 54
    assert first["grand_total"] == 1416.0

    # 4. Spare bill ignores labour charge on calculate
    r_spare = client.post("/api/billing/calculate", json={
        "category": "Spare Parts",
        "gst_mode": "With GST (Tax Invoice)",
        "items": [{
            "part_no": "X1", "product_name": "Part", "cost_price": 500,
            "qty": 1, "gst_percent": 18, "category": "Spare Parts"
        }],
        "labour_charge": 500,
    })
    assert r_spare.status_code == 200
    assert r_spare.json()["totals"]["labour_charge"] == 0.0
    assert r_spare.json()["totals"]["grand_total"] == 1062.0


# ---------------- Save, DB Persistence, Print & Validation Tests ----------------

def test_save_and_print_service_bill_labour_only_gst(client, temp_service_spare):
    _, created = temp_service_spare
    res = client.post("/api/billing/save", json={
        "category": "Service",
        "buyer_type": "Customer",
        "gst_mode": "With GST (Tax Invoice)",
        "customer_name": "Ravi Kumar",
        "mobile": "9876543210",
        "address": "Harur",
        "gstin": "",
        "labour_charge": 500.0,
        "labour_description": "Motor Repair",
        "items": [],
    })
    assert res.status_code == 200
    data = res.json()
    created.append(data["invoice_no"])
    assert data["labour_charge"] == 500.0
    assert data["labour_description"] == "Motor Repair"
    assert data["grand_total"] == 590.0

    # Verify DB persistence & to_dict()
    db = SessionLocal()
    inv = db.query(Invoice).filter(Invoice.invoice_no == data["invoice_no"]).first()
    assert inv is not None
    assert inv.labour_charge == 500.0
    assert inv.labour_description == "Motor Repair"
    assert inv.base_total == 500.0
    assert inv.gst_amount == 90.0
    assert inv.grand_total == 590.0
    d = inv.to_dict()
    assert d["labour_charge"] == 500.0
    assert d["labour_description"] == "Motor Repair"
    db.close()

    # Print view shows LABOUR line item and NOT Legacy message
    r_print = client.get(f"/invoice/{data['invoice_no']}/print")
    assert r_print.status_code == 200
    assert "TAX INVOICE" in r_print.text
    assert "LABOUR" in r_print.text
    assert "Motor Repair" in r_print.text
    assert "Taxable Value:" in r_print.text
    assert "590.00" in r_print.text
    assert "Legacy Invoice Record" not in r_print.text


def test_save_and_print_service_bill_mixed_gst_and_non_gst(client, temp_service_spare):
    prod, created = temp_service_spare

    # Mixed WITH GST: 1 x Test Brake Cable (₹900 + ₹162 GST) + ₹500 Labour (+ ₹90 GST)
    res_gst = client.post("/api/billing/save", json={
        "category": "Service",
        "buyer_type": "Customer",
        "gst_mode": "With GST (Tax Invoice)",
        "customer_name": "Karthik",
        "mobile": "9876543211",
        "address": "Dharmapuri",
        "labour_charge": 500.0,
        "labour_description": "Controller Repair",
        "items": [{
            "part_no": prod.part_no,
            "product_name": prod.name,
            "price": 900.0,
            "qty": 1,
            "subtotal": 900.0,
            "gst_percent": 18.0,
            "gst_amount": 162.0,
            "total": 1062.0,
        }],
    })
    assert res_gst.status_code == 200
    inv_no_gst = res_gst.json()["invoice_no"]
    created.append(inv_no_gst)
    assert res_gst.json()["grand_total"] == 1652.0  # (900 + 500) + (162 + 90)

    r_print_gst = client.get(f"/invoice/{inv_no_gst}/print")
    assert r_print_gst.status_code == 200
    assert "Spare Parts Total:" in r_print_gst.text
    assert "Labour Charge:" in r_print_gst.text
    assert "Controller Repair" in r_print_gst.text
    assert "Taxable Value:" in r_print_gst.text
    assert "1,400.00" in r_print_gst.text
    assert "252.00" in r_print_gst.text
    assert "1,652.00" in r_print_gst.text

    # Stock reduced by exactly 1
    db = SessionLocal()
    updated = db.query(Product).filter(Product.part_no == prod.part_no).first()
    assert updated.stock_qty == 9
    db.close()

    # Mixed WITHOUT GST: 1 x Test Brake Cable (₹900) + ₹250.50 Labour => ₹1,150.50
    res_no_gst = client.post("/api/billing/save", json={
        "category": "Service",
        "buyer_type": "Customer",
        "gst_mode": "Without GST (Estimate / Cash)",
        "customer_name": "Senthil",
        "mobile": "9876543212",
        "address": "Harur",
        "labour_charge": 250.50,
        "labour_description": "General Service",
        "items": [{
            "part_no": prod.part_no,
            "product_name": prod.name,
            "price": 900.0,
            "qty": 1,
            "subtotal": 900.0,
            "gst_percent": 0.0,
            "gst_amount": 0.0,
            "total": 900.0,
        }],
    })
    assert res_no_gst.status_code == 200
    inv_no_est = res_no_gst.json()["invoice_no"]
    created.append(inv_no_est)
    assert res_no_gst.json()["grand_total"] == 1150.50

    r_print_est = client.get(f"/invoice/{inv_no_est}/print")
    assert r_print_est.status_code == 200
    assert "ESTIMATE" in r_print_est.text
    assert "General Service" in r_print_est.text
    assert "1,150.50" in r_print_est.text


def test_service_bill_zero_labour_and_validation_rules(client, temp_service_spare):
    prod, created = temp_service_spare

    # 1. Service bill with spare parts and zero labour
    res = client.post("/api/billing/save", json={
        "category": "Service",
        "buyer_type": "Customer",
        "gst_mode": "With GST (Tax Invoice)",
        "customer_name": "Mani",
        "mobile": "9876543213",
        "labour_charge": 0.0,
        "labour_description": "",
        "items": [{
            "part_no": prod.part_no,
            "product_name": prod.name,
            "price": 900.0,
            "qty": 1,
            "subtotal": 900.0,
            "gst_percent": 18.0,
            "gst_amount": 162.0,
            "total": 1062.0,
        }],
    })
    assert res.status_code == 200
    inv_no = res.json()["invoice_no"]
    created.append(inv_no)
    assert res.json()["grand_total"] == 1062.0

    r_print = client.get(f"/invoice/{inv_no}/print")
    assert r_print.status_code == 200
    assert "Base Amount:" in r_print.text
    assert "LABOUR" not in r_print.text

    # 2. Service bill empty items & zero labour => 422
    r_empty = client.post("/api/billing/save", json={
        "category": "Service",
        "buyer_type": "Customer",
        "gst_mode": "With GST (Tax Invoice)",
        "customer_name": "Empty",
        "mobile": "9876543214",
        "labour_charge": 0.0,
        "items": [],
    })
    assert r_empty.status_code == 422

    # 3. Spare bill with non-zero labour => 422
    r_spare_lab = client.post("/api/billing/save", json={
        "category": "Spare Parts",
        "buyer_type": "Customer",
        "gst_mode": "With GST (Tax Invoice)",
        "customer_name": "Spare Buyer",
        "mobile": "9876543215",
        "labour_charge": 200.0,
        "items": [{
            "part_no": prod.part_no,
            "product_name": prod.name,
            "price": 900.0,
            "qty": 1,
            "subtotal": 900.0,
            "gst_percent": 18.0,
            "gst_amount": 162.0,
            "total": 1062.0,
        }],
    })
    assert r_spare_lab.status_code == 422

    # 4. Estimate print for labour-only service bill
    r_est = client.post("/estimate/print", json={
        "category": "Service",
        "gst_mode": "With GST (Tax Invoice)",
        "customer_name": "Est Customer",
        "mobile": "9876543216",
        "invoice_no": "ESTIMATE-LAB1",
        "labour_charge": 400.0,
        "labour_description": "Brake Tuning",
        "items": [],
        "totals": {},
    })
    assert r_est.status_code == 200
    assert "LABOUR" in r_est.text
    assert "Brake Tuning" in r_est.text
    assert "472.00" in r_est.text

    # 5. Export includes Labour Charge columns
    r_exp = client.get("/api/invoices/export?format=csv")
    assert r_exp.status_code == 200
    assert b"Labour Charge" in r_exp.content
    assert b"Labour Description" in r_exp.content
