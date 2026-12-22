import pytest
from datetime import date
from fastapi.testclient import TestClient

from main import app
from database import SessionLocal, init_db
from models import Worker, Attendance, SalaryAdvance
from services.attendance_service import (
    seed_default_workers,
    save_daily_attendance,
    get_daily_attendance_register,
    calculate_worker_salary,
    calculate_monthly_payroll,
    ALLOWED_PAID_LEAVES
)


@pytest.fixture(scope="module")
def client():
    init_db()
    with TestClient(app) as c:
        c.cookies.set("sb_access_token", "local-dev-session-token-admin")
        yield c
    db = SessionLocal()
    db.query(Attendance).delete()
    db.query(SalaryAdvance).delete()
    db.commit()
    db.close()


@pytest.fixture
def db():
    init_db()
    session = SessionLocal()
    def cleanup():
        test_workers = session.query(Worker).filter(Worker.name.like("Test %")).all()
        w_ids = [w.id for w in test_workers]
        if w_ids:
            session.query(Attendance).filter(Attendance.worker_id.in_(w_ids)).delete(synchronize_session=False)
            session.query(SalaryAdvance).filter(SalaryAdvance.worker_id.in_(w_ids)).delete(synchronize_session=False)
            session.query(Worker).filter(Worker.id.in_(w_ids)).delete(synchronize_session=False)
        session.query(Attendance).filter(Attendance.date == date(2026, 10, 8)).delete(synchronize_session=False)
        session.commit()
    cleanup()
    try:
        yield session
    finally:
        cleanup()
        session.close()


def test_seed_workers(db):
    workers = seed_default_workers(db)
    assert len(workers) >= 2
    names = [w.name for w in workers]
    assert any("A1" in n for n in names)
    assert any("A2" in n for n in names)


def test_daily_attendance_save_and_retrieve(db):
    workers = seed_default_workers(db)
    w1 = workers[0]
    w2 = workers[1]

    target_date = date(2026, 10, 8)
    records = [
        {"worker_id": w1.id, "status": "P", "notes": "On time"},
        {"worker_id": w2.id, "status": "A", "notes": "Medical leave"}
    ]
    saved = save_daily_attendance(target_date, records, db)
    assert len(saved) == 2

    # Retrieve
    reg = get_daily_attendance_register(target_date, db)
    reg_map = {r["worker_id"]: r for r in reg}
    assert reg_map[w1.id]["status"] == "P"
    assert reg_map[w2.id]["status"] == "A"
    assert reg_map[w2.id]["notes"] == "Medical leave"


def test_salary_rule_a1_present_26_days_salary_is_same(db):
    """
    26 working days (Sundays holiday), 0 leaves => Full monthly salary.
    """
    worker = Worker(name="Test A1", monthly_salary=26000.0, role="Mechanic", active=True)
    db.add(worker)
    db.commit()
    db.refresh(worker)

    year, month = 2026, 4
    records = [
        Attendance(worker_id=worker.id, date=date(year, month, day), day_name="Weekday", status="P")
        for day in range(1, 27)
    ]
    db.add_all(records)
    db.commit()

    sal = calculate_worker_salary(worker, year, month, db)
    assert sal["divisor_days"] == 26
    assert sal["present_days"] == 26.0
    assert sal["absent_days"] == 0.0
    assert sal["payable_days"] == 26.0
    assert sal["deductible_leave_days"] == 0.0
    assert sal["deduction_amount"] == 0.0
    assert sal["daily_wage"] == 1000.0
    assert sal["net_payable_salary"] == 26000.0
    assert "Full Salary" in sal["rule_tag"]


def test_salary_rule_a2_present_25_days_1_leave_salary_is_same(db):
    """
    25 present + 1 leave on 26 working days => 1 paid leave applied, 26 payable => Full monthly salary.
    """
    worker = Worker(name="Test A2", monthly_salary=26000.0, role="Mechanic", active=True)
    db.add(worker)
    db.commit()
    db.refresh(worker)

    year, month = 2026, 4
    records = [
        Attendance(worker_id=worker.id, date=date(year, month, day), day_name="Weekday", status="P")
        for day in range(1, 26)
    ]
    records.append(Attendance(worker_id=worker.id, date=date(year, month, 26), day_name="Weekday", status="A"))
    db.add_all(records)
    db.commit()

    sal = calculate_worker_salary(worker, year, month, db)
    assert sal["divisor_days"] == 26
    assert sal["present_days"] == 25.0
    assert sal["absent_days"] == 1.0
    assert sal["paid_leaves_used"] == 1.0
    assert sal["payable_days"] == 26.0
    assert sal["deductible_leave_days"] == 0.0
    assert sal["deduction_amount"] == 0.0
    assert sal["net_payable_salary"] == 26000.0
    assert "1 Paid Leave Applied" in sal["rule_tag"]


def test_salary_rule_2_days_leave_reduces_1_day_salary(db):
    """
    24 present + 2 leaves on 26 working days => 1 paid leave, 1 unpaid => 25 payable days.
    """
    worker = Worker(name="Test A3", monthly_salary=26000.0, role="Mechanic", active=True)
    db.add(worker)
    db.commit()
    db.refresh(worker)

    year, month = 2026, 4
    records = [
        Attendance(worker_id=worker.id, date=date(year, month, day), day_name="Weekday", status="P")
        for day in range(1, 25)
    ]
    records.append(Attendance(worker_id=worker.id, date=date(year, month, 25), day_name="Weekday", status="A"))
    records.append(Attendance(worker_id=worker.id, date=date(year, month, 26), day_name="Weekday", status="A"))
    db.add_all(records)
    db.commit()

    sal = calculate_worker_salary(worker, year, month, db)
    assert sal["divisor_days"] == 26
    assert sal["present_days"] == 24.0
    assert sal["absent_days"] == 2.0
    assert sal["paid_leaves_used"] == 1.0
    assert sal["deductible_leave_days"] == 1.0
    assert sal["payable_days"] == 25.0
    assert sal["daily_wage"] == 1000.0
    assert sal["deduction_amount"] == 1000.0
    assert sal["net_payable_salary"] == 25000.0
    assert "1 Day Reduced" in sal["rule_tag"]


def test_salary_rule_3_days_leave_reduces_2_days_salary(db):
    """
    23 present + 3 leaves on 26 working days => 1 paid leave, 2 deducted => 24 payable days.
    """
    worker = Worker(name="Test A4", monthly_salary=26000.0, role="Mechanic", active=True)
    db.add(worker)
    db.commit()
    db.refresh(worker)

    year, month = 2026, 4
    records = [
        Attendance(worker_id=worker.id, date=date(year, month, day), day_name="Weekday", status="P")
        for day in range(1, 24)
    ]
    for day in [24, 25, 26]:
        records.append(Attendance(worker_id=worker.id, date=date(year, month, day), day_name="Weekday", status="A"))
    db.add_all(records)
    db.commit()

    sal = calculate_worker_salary(worker, year, month, db)
    assert sal["divisor_days"] == 26
    assert sal["absent_days"] == 3.0
    assert sal["deductible_leave_days"] == 2.0
    assert sal["payable_days"] == 24.0
    assert sal["daily_wage"] == 1000.0
    assert sal["deduction_amount"] == 2000.0
    assert sal["net_payable_salary"] == 24000.0


def test_salary_daily_payable_partial_month(db):
    """
    Partial month (e.g. 10 present days out of 26 working days on ₹10,000/mo):
    Payable on everyday basis: 10 / 26 * 10000 = ₹3,846.15 (NOT full ₹10,000!).
    """
    worker = Worker(name="Test Partial", monthly_salary=10000.0, role="Battery Specialist", active=True)
    db.add(worker)
    db.commit()
    db.refresh(worker)

    year, month = 2026, 12
    records = [
        Attendance(worker_id=worker.id, date=date(year, month, day), day_name="Weekday", status="P")
        for day in range(1, 11)
    ]
    db.add_all(records)
    db.commit()

    sal = calculate_worker_salary(worker, year, month, db)
    assert sal["divisor_days"] == 26
    assert sal["daily_wage"] == 384.62
    assert sal["present_days"] == 10.0
    assert sal["absent_days"] == 0.0
    assert sal["paid_leaves_used"] == 0.0
    assert sal["payable_days"] == 10.0
    assert sal["earned_salary"] == 3846.15
    assert sal["net_payable_salary"] == 3846.15
    assert sal["is_full_month"] is False


def test_salary_daily_payable_zero_and_with_paid_leave(db):
    worker = Worker(name="Test Daily Leave", monthly_salary=26000.0, role="Helper", active=True)
    db.add(worker)
    db.commit()
    db.refresh(worker)

    # 0 days marked => ₹0 payable
    sal_zero = calculate_worker_salary(worker, 2026, 12, db)
    assert sal_zero["payable_days"] == 0.0
    assert sal_zero["net_payable_salary"] == 0.0

    # 10 present + 2 absent => 10 + 1 paid leave = 11 payable days => ₹11,000
    records = [
        Attendance(worker_id=worker.id, date=date(2026, 12, day), day_name="Weekday", status="P")
        for day in range(1, 11)
    ]
    records.append(Attendance(worker_id=worker.id, date=date(2026, 12, 11), day_name="Weekday", status="A"))
    records.append(Attendance(worker_id=worker.id, date=date(2026, 12, 12), day_name="Weekday", status="A"))
    db.add_all(records)
    db.commit()

    sal_partial_leave = calculate_worker_salary(worker, 2026, 12, db)
    assert sal_partial_leave["present_days"] == 10.0
    assert sal_partial_leave["absent_days"] == 2.0
    assert sal_partial_leave["paid_leaves_used"] == 1.0
    assert sal_partial_leave["deductible_leave_days"] == 1.0
    assert sal_partial_leave["payable_days"] == 11.0
    assert sal_partial_leave["net_payable_salary"] == 11000.0


def test_advance_deduction(db):
    worker = Worker(name="Test Advance", monthly_salary=26000.0, role="Helper", active=True)
    db.add(worker)
    db.commit()
    db.refresh(worker)

    # Mark 26 present days + 1 advance of 2000 in April
    records = [
        Attendance(worker_id=worker.id, date=date(2026, 4, day), day_name="Weekday", status="P")
        for day in range(1, 27)
    ]
    db.add_all(records)
    adv = SalaryAdvance(worker_id=worker.id, date=date(2026, 4, 15), amount=2000.0, notes="Emergency")
    db.add(adv)
    db.commit()

    sal = calculate_worker_salary(worker, 2026, 4, db)
    assert sal["total_advances"] == 2000.0
    assert sal["net_payable_salary"] == 24000.0


def test_pay_slip_renders_26_days_and_daily_payable(client, db):
    worker = Worker(name="Test Slip", monthly_salary=10000.0, role="Battery Specialist", active=True)
    db.add(worker)
    db.commit()
    db.refresh(worker)

    records = [
        Attendance(worker_id=worker.id, date=date(2026, 12, day), day_name="Weekday", status="P")
        for day in range(1, 11)
    ]
    db.add_all(records)
    db.commit()

    res = client.get(f"/attendance/pay-slip/{worker.id}?year=2026&month=12")
    assert res.status_code == 200
    assert "26 Days" in res.text
    assert "384.62" in res.text
    assert "10.0 / 26 Days" in res.text
    assert "3,846.15" in res.text
    assert "PAID IN FULL" not in res.text


def test_api_attendance_endpoints(client):
    # GET /attendance page
    res = client.get("/attendance")
    assert res.status_code == 200
    assert "Worker Attendance" in res.text
    assert "Daily Attendance Register" in res.text

    # POST /api/attendance/daily
    post_res = client.post("/api/attendance/daily", json={
        "date": "2026-10-08",
        "records": [
            {"worker_id": 1, "status": "P", "notes": "Test Note"}
        ]
    })
    assert post_res.status_code == 200
    assert post_res.json()["success"] is True

    # GET /api/attendance/daily
    get_res = client.get("/api/attendance/daily?date_str=2026-10-08")
    assert get_res.status_code == 200
    assert len(get_res.json()["records"]) > 0

    # GET /api/attendance/payroll
    pay_res = client.get("/api/attendance/payroll?year=2026&month=10")
    assert pay_res.status_code == 200
    data = pay_res.json()
    assert "total_net_payroll" in data
    assert "worker_salaries" in data

    # GET /api/attendance/export
    exp_res = client.get("/api/attendance/export?year=2026&month=10")
    assert exp_res.status_code == 200
    assert "text/csv" in exp_res.headers["content-type"]
    assert b"Worker Name" in exp_res.content

    # GET /attendance/pay-slip/1
    slip_res = client.get("/attendance/pay-slip/1?year=2026&month=10")
    assert slip_res.status_code == 200
    assert "PAY SLIP" in slip_res.text
