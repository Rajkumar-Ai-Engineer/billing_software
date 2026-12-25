import pytest
from fastapi.testclient import TestClient

from main import app
from database import SessionLocal
from models import Product, Invoice, Battery, StockMovement
from schemas import InvoiceCreate, InvoiceItemIn, BatteryCreate


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    baseline_stocks = {
        p.part_no: p.stock_qty
        for p in db.query(Product).filter(Product.part_no.in_(["A1", "S1", "ALFA-R1"])).all()
    }
    db.close()

    with TestClient(app) as c:
        c.cookies.set("sb_access_token", "local-dev-session-token-admin")
        yield c

    db = SessionLocal()
    for part, qty in baseline_stocks.items():
        p = db.query(Product).filter(Product.part_no == part).first()
        if p:
            p.stock_qty = qty
    db.query(StockMovement).delete()
    db.commit()
    from services.excel_sync import sync_products_to_excel_files
    sync_products_to_excel_files(db)
    db.close()


# =============================================================================
# Issue 1: Customer Price vs Dealer Price
# =============================================================================

def test_customer_price_displayed_by_default_and_dealer_restricted():
    with TestClient(app) as c:
        c.cookies.set("sb_access_token", "local-dev-session-token-admin")

        # 1. Spare Parts default (Customer): A1 cost 1000 -> 1800 (80% margin)
        r_cust = c.get("/api/billing/products?bill_category=Spare Parts")
        assert r_cust.status_code == 200
        a1_cust = next(p for p in r_cust.json() if p["part_no"] == "A1")
        assert a1_cust["selling_price"] == 1800.0

        # 2. Spare Parts explicit Dealer: A1 cost 1000 -> 1400 (40% margin)
        r_deal = c.get("/api/billing/products?bill_category=Spare Parts&buyer_type=Dealer")
        assert r_deal.status_code == 200
        a1_deal = next(p for p in r_deal.json() if p["part_no"] == "A1")
        assert a1_deal["selling_price"] == 1400.0

        # 3. Service Bill must NEVER display Dealer price even if buyer_type=Dealer is passed
        r_serv = c.get("/api/billing/products?bill_category=Service&buyer_type=Dealer")
        assert r_serv.status_code == 200
        s1_serv = next(p for p in r_serv.json() if p["part_no"] == "S1")
        a1_serv = next(p for p in r_serv.json() if p["part_no"] == "A1")
        assert s1_serv["selling_price"] == 900.0   # 500 * 1.80
        assert a1_serv["selling_price"] == 1800.0  # 1000 * 1.80

        # 4. Vehicle Bill must NEVER display Dealer price for spare parts
        r_veh = c.get("/api/billing/products?bill_category=Vehicle Sales&buyer_type=Dealer")
        assert r_veh.status_code == 200
        a1_veh = next(p for p in r_veh.json() if p["part_no"] == "A1")
        alfa_veh = next(p for p in r_veh.json() if p["part_no"] == "ALFA-R1")
        assert a1_veh["selling_price"] == 1800.0
        assert alfa_veh["selling_price"] == 86250.0


def test_calculate_and_save_enforce_customer_price_outside_dealer_sections(client):
    db = SessionLocal()
    p_s1 = db.query(Product).filter(Product.part_no == "S1").first()
    orig_s1 = p_s1.stock_qty
    p_s1.stock_qty = 10
    db.commit()
    db.close()

    # Calculate for Service even with buyer_type=Dealer must return Customer price (900.0)
    r_calc = client.post("/api/billing/calculate", json={
        "category": "Service",
        "buyer_type": "Dealer",
        "gst_mode": "With GST (Tax Invoice)",
        "items": [{
            "part_no": "S1",
            "product_name": "General EV Service & Checkup",
            "cost_price": 500.0,
            "gst_percent": 18.0,
            "category": "Service",
            "qty": 1
        }]
    })
    assert r_calc.status_code == 200
    assert r_calc.json()["items"][0]["unit_price"] == 900.0

    # Save Service invoice even if buyer_type=Dealer is sent -> stored as Customer at 900 + 18% GST = 1062
    r_save = client.post("/api/billing/save", json={
        "category": "Service",
        "buyer_type": "Dealer",
        "gst_mode": "With GST (Tax Invoice)",
        "customer_name": "Customer Price Check",
        "mobile": "9876543210",
        "items": [{
            "part_no": "S1",
            "product_name": "General EV Service & Checkup",
            "price": 700.0,
            "qty": 1,
            "subtotal": 700.0,
            "gst_percent": 18.0,
            "gst_amount": 126.0,
            "total": 826.0
        }]
    })
    assert r_save.status_code == 200
    saved = r_save.json()
    assert saved["grand_total"] == 1062.0

    inv_no = saved["invoice_no"]
    db = SessionLocal()
    inv = db.query(Invoice).filter(Invoice.invoice_no == inv_no).first()
    assert inv is not None
    assert inv.buyer_type == "Customer"
    assert inv.items[0].price == 900.0
    db.delete(inv)
    db.query(StockMovement).filter(StockMovement.ref == inv_no).delete()
    p_s1 = db.query(Product).filter(Product.part_no == "S1").first()
    p_s1.stock_qty = orig_s1
    db.commit()
    db.close()


def test_products_page_and_spare_bill_customer_defaults(client):
    r_prod = client.get("/products")
    assert r_prod.status_code == 200
    assert "data-selling-customer=" in r_prod.text

    r_spare = client.get("/spare-bill")
    assert r_spare.status_code == 200
    assert 'value="Customer" checked autocomplete="off"' in r_spare.text
    assert "/static/js/billing.js?v=3" in r_spare.text


def test_spare_bill_dealer_calculate_save_and_print(client):
    db = SessionLocal()
    p_a1 = db.query(Product).filter(Product.part_no == "A1").first()
    orig_a1 = p_a1.stock_qty
    p_a1.stock_qty = 10
    db.commit()
    db.close()

    # 1. Calculate Dealer cart for qty=2 -> 1400 * 2 = 2800, GST 18% = 504, Total = 3304
    r_calc = client.post("/api/billing/calculate", json={
        "category": "Spare Parts",
        "buyer_type": "Dealer",
        "gst_mode": "With GST (Tax Invoice)",
        "items": [{
            "part_no": "A1",
            "product_name": "EV Motor Controller",
            "cost_price": 1000.0,
            "gst_percent": 18.0,
            "category": "Spare Parts",
            "qty": 2
        }]
    })
    assert r_calc.status_code == 200
    calc_data = r_calc.json()
    assert calc_data["items"][0]["unit_price"] == 1400.0
    assert calc_data["items"][0]["subtotal"] == 2800.0
    assert calc_data["items"][0]["gst_amount"] == 504.0
    assert calc_data["items"][0]["total"] == 3304.0
    assert calc_data["totals"]["grand_total"] == 3304.0

    # 2. Save Dealer invoice
    r_save = client.post("/api/billing/save", json={
        "category": "Spare Parts",
        "buyer_type": "Dealer",
        "gst_mode": "With GST (Tax Invoice)",
        "customer_name": "Dealer Buyer",
        "mobile": "9876543210",
        "items": [{
            "part_no": "A1",
            "product_name": "EV Motor Controller",
            "price": 1400.0,
            "qty": 2,
            "subtotal": 2800.0,
            "gst_percent": 18.0,
            "gst_amount": 504.0,
            "total": 3304.0
        }]
    })
    assert r_save.status_code == 200
    saved = r_save.json()
    assert saved["grand_total"] == 3304.0

    inv_no = saved["invoice_no"]
    db = SessionLocal()
    inv = db.query(Invoice).filter(Invoice.invoice_no == inv_no).first()
    assert inv is not None
    assert inv.buyer_type == "Dealer"
    assert inv.base_total == 2800.0
    assert inv.gst_amount == 504.0
    assert inv.grand_total == 3304.0
    assert inv.items[0].price == 1400.0
    assert inv.items[0].qty == 2
    db.close()

    # 3. Print invoice displays Dealer buyer_type and Dealer unit price
    r_print = client.get(f"/invoice/{inv_no}/print")
    assert r_print.status_code == 200
    assert "Dealer" in r_print.text
    assert "1,400.00" in r_print.text
    assert "3,304.00" in r_print.text

    # Cleanup
    db = SessionLocal()
    inv = db.query(Invoice).filter(Invoice.invoice_no == inv_no).first()
    if inv:
        db.delete(inv)
    db.query(StockMovement).filter(StockMovement.ref == inv_no).delete()
    p_a1 = db.query(Product).filter(Product.part_no == "A1").first()
    p_a1.stock_qty = orig_a1
    db.commit()
    db.close()


# =============================================================================
# Issue 2: Mobile Number Validation & +91 Formatting for Save & WhatsApp
# =============================================================================

def test_mobile_validation_schema_and_formatting():
    def make_inv(mobile_val: str):
        return InvoiceCreate(
            category="Spare Parts",
            customer_name="Mobile Test",
            mobile=mobile_val,
            items=[InvoiceItemIn(
                part_no="A1",
                product_name="EV Motor Controller",
                price=1800.0,
                qty=1,
                subtotal=1800.0,
                gst_percent=18.0,
                gst_amount=324.0,
                total=2124.0
            )]
        )

    # Valid 10-digit input auto-formatted with +91 and preserving all 10 digits (including last 2 digits)
    inv_10 = make_inv("9876543210")
    assert inv_10.mobile == "+919876543210"
    assert inv_10.mobile.endswith("10")

    # Valid +91 or 91 prefixed 12-digit input
    assert make_inv("+919876543210").mobile == "+919876543210"
    assert make_inv("919876543210").mobile == "+919876543210"

    # Reject < 10 digits, > 10 digits, or non-digits
    for bad in ("987654321", "98765432101", "123456789012", "98765abcde"):
        with pytest.raises(ValueError):
            make_inv(bad)


def test_save_invoice_and_print_complete_mobile_with_country_code(client):
    db = SessionLocal()
    p_a1 = db.query(Product).filter(Product.part_no == "A1").first()
    orig_a1 = p_a1.stock_qty
    p_a1.stock_qty = 10
    db.commit()
    db.close()

    r = client.post("/api/billing/save", json={
        "category": "Spare Parts",
        "buyer_type": "Customer",
        "gst_mode": "With GST (Tax Invoice)",
        "customer_name": "WhatsApp Customer",
        "mobile": "9876543210",
        "items": [{
            "part_no": "A1",
            "product_name": "EV Motor Controller",
            "price": 1800.0,
            "qty": 1,
            "subtotal": 1800.0,
            "gst_percent": 18.0,
            "gst_amount": 324.0,
            "total": 2124.0
        }]
    })
    assert r.status_code == 200
    data = r.json()
    assert data["mobile"] == "+919876543210"

    inv_no = data["invoice_no"]
    r_print = client.get(f"/invoice/{inv_no}/print")
    assert r_print.status_code == 200
    assert "+919876543210" in r_print.text

    # Estimate print also formats complete +919876543210
    r_est = client.post("/estimate/print", json={
        "category": "Spare Parts",
        "customer_name": "Est Customer",
        "mobile": "9876543210",
        "items": [],
        "totals": {"base_total": 0.0, "gst_amount": 0.0, "grand_total": 0.0}
    })
    assert r_est.status_code == 200
    assert "+919876543210" in r_est.text

    # Cleanup
    db = SessionLocal()
    inv = db.query(Invoice).filter(Invoice.invoice_no == inv_no).first()
    if inv:
        db.delete(inv)
    db.query(StockMovement).filter(StockMovement.ref == inv_no).delete()
    p_a1 = db.query(Product).filter(Product.part_no == "A1").first()
    p_a1.stock_qty = orig_a1
    db.commit()
    db.close()


def test_mobile_ui_has_prefix_and_10_digit_constraints(client):
    for route in ("/spare-bill", "/service-bill", "/vehicle-bill"):
        r = client.get(route)
        assert r.status_code == 200
        assert '<span class="mobile-prefix" aria-hidden="true">+91</span>' in r.text
        assert 'maxlength="10"' in r.text
        assert 'pattern="[0-9]{10}"' in r.text
        assert 'id="cust-mobile-formatted"' in r.text


# =============================================================================
# Issue 3: Battery Barcode Scanning Must Not Automatically Add Stock
# =============================================================================

def test_battery_create_defaults_to_no_product():
    b = BatteryCreate(type="LFP", voltage=48.0, ah=30.0)
    assert b.create_product is False


def test_battery_barcode_generation_does_not_add_stock(client):
    # 1. Default payload (without create_product) creates Battery tracking only, no Product
    r1 = client.post("/api/batteries/generate", json={
        "type": "LFP",
        "voltage": 48.0,
        "ah": 30.0
    })
    assert r1.status_code == 200
    d1 = r1.json()
    s1 = d1["serial"]
    assert d1["success"] is True
    assert len(d1["barcode_base64"]) > 50

    db = SessionLocal()
    assert db.query(Battery).filter(Battery.serial == s1).first() is not None
    assert db.query(Product).filter(Product.part_no == s1).first() is None
    assert db.query(StockMovement).filter(StockMovement.part_no == s1).first() is None
    db.close()

    # 2. Explicit create_product=True registers catalog entry with stock_qty=0 (never auto-adds stock)
    r2 = client.post("/api/batteries/generate", json={
        "type": "Li-Ion",
        "voltage": 60.0,
        "ah": 32.0,
        "create_product": True
    })
    assert r2.status_code == 200
    d2 = r2.json()
    s2 = d2["serial"]

    db = SessionLocal()
    prod2 = db.query(Product).filter(Product.part_no == s2).first()
    assert prod2 is not None
    assert prod2.stock_qty == 0
    assert db.query(StockMovement).filter(StockMovement.part_no == s2).first() is None
    db.close()

    # 3. Stock can be added separately via designated stock-in endpoint
    r_add = client.post("/api/products/quick-add", json={
        "part_no": s2,
        "change": 1,
        "reason": "Stock In after Battery Barcode"
    })
    assert r_add.status_code == 200
    assert r_add.json()["stock_qty"] == 1

    # 4. Cleanup test records
    db = SessionLocal()
    db.query(StockMovement).filter(StockMovement.part_no.in_([s1, s2])).delete(synchronize_session=False)
    db.query(Battery).filter(Battery.serial.in_([s1, s2])).delete(synchronize_session=False)
    db.query(Product).filter(Product.part_no.in_([s1, s2])).delete(synchronize_session=False)
    db.commit()
    from services.excel_sync import sync_products_to_excel_files
    sync_products_to_excel_files(db)
    db.close()


def test_battery_page_checkbox_unchecked_by_default(client):
    r = client.get("/battery-barcode")
    assert r.status_code == 200
    assert '<input type="checkbox" id="battery-create-product">' in r.text
    assert 'id="battery-create-product" checked' not in r.text


# =============================================================================
# GST Mode Selection across Spare, Service, and Vehicle Bills
# =============================================================================

@pytest.mark.parametrize(
    "category,part_no,name,cost,gst_pct,margin_pct,gst_mode,exp_price,exp_gst,exp_total,exp_doc_title",
    [
        ("Spare Parts", "A1", "EV Motor Controller", 1000.0, 18.0, None, "With GST (Tax Invoice)", 1800.0, 324.0, 2124.0, "TAX INVOICE"),
        ("Spare Parts", "A1", "EV Motor Controller", 1000.0, 18.0, None, "Without GST (Estimate / Cash)", 1800.0, 0.0, 1800.0, "ESTIMATE"),
        ("Service", "S1", "General EV Service & Checkup", 500.0, 18.0, None, "With GST (Tax Invoice)", 900.0, 162.0, 1062.0, "TAX INVOICE"),
        ("Service", "S1", "General EV Service & Checkup", 500.0, 18.0, None, "Without GST (Estimate / Cash)", 900.0, 0.0, 900.0, "ESTIMATE"),
        ("Vehicle Sales", "ALFA-R1", "ALFA R1", 75000.0, 5.0, 15.0, "With GST (Tax Invoice)", 86250.0, 4312.50, 90562.50, "TAX INVOICE"),
        ("Vehicle Sales", "ALFA-R1", "ALFA R1", 75000.0, 5.0, 15.0, "Without GST (Estimate / Cash)", 86250.0, 0.0, 86250.0, "ESTIMATE"),
    ],
)
def test_gst_mode_calculate_save_and_print_across_all_bills(
    client,
    category,
    part_no,
    name,
    cost,
    gst_pct,
    margin_pct,
    gst_mode,
    exp_price,
    exp_gst,
    exp_total,
    exp_doc_title,
):
    db = SessionLocal()
    prod = db.query(Product).filter(Product.part_no == part_no).first()
    orig_stock = prod.stock_qty
    prod.stock_qty = 10
    db.commit()
    db.close()

    calc_payload = {
        "category": category,
        "buyer_type": "Customer",
        "gst_mode": gst_mode,
        "items": [{
            "part_no": part_no,
            "product_name": name,
            "cost_price": cost,
            "gst_percent": gst_pct,
            "category": category,
            "qty": 1,
        }],
    }
    if margin_pct is not None:
        calc_payload["margin_percent"] = margin_pct

    r_calc = client.post("/api/billing/calculate", json=calc_payload)
    assert r_calc.status_code == 200
    calc_data = r_calc.json()
    assert calc_data["items"][0]["unit_price"] == exp_price
    assert calc_data["items"][0]["gst_amount"] == exp_gst
    assert calc_data["totals"]["base_total"] == exp_price
    assert calc_data["totals"]["gst_amount"] == exp_gst
    assert calc_data["totals"]["grand_total"] == exp_total

    save_payload = {
        "category": category,
        "buyer_type": "Customer",
        "gst_mode": gst_mode,
        "margin_percent": margin_pct,
        "customer_name": "GST Mode Tester",
        "mobile": "9876543210",
        "address": "Harur",
        "gstin": "",
        "items": [{
            "part_no": part_no,
            "product_name": name,
            "price": exp_price,
            "qty": 1,
            "subtotal": exp_price,
            "gst_percent": gst_pct if "with gst" in gst_mode.lower() else 0.0,
            "gst_amount": exp_gst,
            "total": exp_total,
        }],
    }
    r_save = client.post("/api/billing/save", json=save_payload)
    assert r_save.status_code == 200
    saved = r_save.json()
    assert saved["grand_total"] == exp_total

    inv_no = saved["invoice_no"]
    db = SessionLocal()
    inv = db.query(Invoice).filter(Invoice.invoice_no == inv_no).first()
    assert inv is not None
    assert inv.gst_mode == gst_mode
    assert inv.base_total == exp_price
    assert inv.gst_amount == exp_gst
    assert inv.grand_total == exp_total
    db.close()

    r_print = client.get(f"/invoice/{inv_no}/print")
    assert r_print.status_code == 200
    assert exp_doc_title in r_print.text

    # Cleanup
    db = SessionLocal()
    inv = db.query(Invoice).filter(Invoice.invoice_no == inv_no).first()
    if inv:
        db.delete(inv)
    db.query(StockMovement).filter(StockMovement.ref == inv_no).delete()
    prod = db.query(Product).filter(Product.part_no == part_no).first()
    prod.stock_qty = orig_stock
    db.commit()
    db.close()


# =============================================================================
# Optional Stock Adjustment Quantity (Price-Only Update Support)
# =============================================================================

def test_stock_adjust_optional_change_for_price_update(client):
    r_page = client.get("/products")
    assert r_page.status_code == 200
    assert 'id="adj-change" class="input-ctrl"' in r_page.text
    assert 'id="adj-change" class="input-ctrl" required' not in r_page.text

    db = SessionLocal()
    prod = db.query(Product).filter(Product.part_no == "A1").first()
    orig_stock = prod.stock_qty
    orig_price = prod.cost_price
    db.close()

    try:
        # 1. Price-only update with change omitted
        r1 = client.post("/api/products/stock-adjust", json={
            "part_no": "A1",
            "price": 1150.0
        })
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["stock_qty"] == orig_stock
        assert d1["cost_price"] == 1150.0

        # 2. Price-only update with change = 0
        r2 = client.post("/api/products/stock-adjust", json={
            "part_no": "A1",
            "change": 0,
            "price": 1200.0
        })
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["stock_qty"] == orig_stock
        assert d2["cost_price"] == 1200.0

        # No 0-change StockMovement should be created
        db = SessionLocal()
        zero_movs = db.query(StockMovement).filter(
            StockMovement.part_no == "A1",
            StockMovement.change == 0
        ).all()
        assert len(zero_movs) == 0
        db.close()

        # 3. Empty adjustment with no price must return 400
        r_bad = client.post("/api/products/stock-adjust", json={
            "part_no": "A1",
            "change": 0
        })
        assert r_bad.status_code == 400
    finally:
        client.post("/api/products/stock-adjust", json={
            "part_no": "A1",
            "change": 0,
            "price": orig_price
        })
