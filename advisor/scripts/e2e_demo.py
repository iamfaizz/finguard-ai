"""Local end-to-end demo (no Docker): backend (8000) + C's forecast (8002) + advisor (8003) must be running.

    python -m scripts.e2e_demo

It registers a demo user, uploads 120 days of seeded transactions, creates a 50,000 / 6-month goal,
prints the backend's OWN verified numbers, then asks the advisor the same questions.
Compare the two: every rupee amount in an answer must appear in the verified numbers.
"""
import csv
import io
import json
import os
import random
import time
from datetime import date, datetime, timedelta

import httpx

BACKEND = os.getenv("BACKEND", "http://127.0.0.1:8000")
ADVISOR = os.getenv("ADVISOR", "http://127.0.0.1:8003")
EMAIL, PASSWORD = "demo@finguard.test", "DemoPass123!"
QUESTIONS = [
    "Can I afford a 20,000 rupee phone this month?",
    "How much did I spend last month?",
    "Am I on track for my savings goal?",
    "Can I afford shoes for 3000 rupees?",
]


def login(c: httpx.Client) -> str:
    r = c.post(f"{BACKEND}/auth/register", json={"email": EMAIL, "password": PASSWORD})
    if r.status_code == 409:
        r = c.post(f"{BACKEND}/auth/login", json={"email": EMAIL, "password": PASSWORD})
    r.raise_for_status()
    return r.json()["access_token"]


def make_csv() -> bytes:
    rnd, today, rows = random.Random(42), datetime.now().replace(second=0, microsecond=0), []
    for d in range(120, 0, -1):
        day = (today - timedelta(days=d)).replace(hour=12, minute=0)

        def add(amount, merchant, kind, minute=0):
            rows.append([(day + timedelta(minutes=minute)).isoformat(), amount, merchant, kind])

        if day.day == 1:
            add(55000, "Salary Credit", "credit")
        if day.day == 5:
            add(14000, "House Rent", "debit")
        add(rnd.randint(200, 450), rnd.choice(["Zomato", "Swiggy"]), "debit", 5)
        if d % 7 == 0:
            add(rnd.randint(1500, 2200), "DMart", "debit", 10)
        if d % 3 == 0:
            add(rnd.randint(120, 300), "Uber", "debit", 15)
        if d % 30 == 0:
            add(649, "Netflix", "debit", 20)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["timestamp", "amount", "merchant", "txn_type"])
    w.writerows(rows)
    return out.getvalue().encode()


def main() -> None:
    with httpx.Client(timeout=120) as c:
        token = login(c)
        h = {"Authorization": f"Bearer {token}"}
        r = c.post(f"{BACKEND}/transactions/upload", headers=h, files={"file": ("demo.csv", make_csv(), "text/csv")})
        print("upload:", r.status_code, r.json() if r.status_code < 400 else r.text)

        print("waiting for categories (backend worker, up to 90 s)...")
        for _ in range(18):
            rows = c.get(f"{BACKEND}/transactions", headers=h, params={"limit": 200}).json()
            todo = sum(1 for t in rows if t["category"] == "Uncategorized")
            print(f"  uncategorized among newest 200: {todo}")
            if todo == 0:
                break
            time.sleep(5)

        if not c.get(f"{BACKEND}/goals", headers=h).json():
            m = date.today().month + 6
            target = date(date.today().year + (m - 1) // 12, (m - 1) % 12 + 1, min(date.today().day, 28))
            r = c.post(f"{BACKEND}/goals", headers=h,
                       json={"name": "Emergency fund", "target": "50000", "saved": "0", "target_date": target.isoformat()})
            print("goal:", r.status_code)

        print("\n=== backend verified numbers (the ground truth) ===")
        t = f"{BACKEND}/api/advisor-tools"
        for name, resp in [
            ("spending last month", c.get(f"{t}/spending-summary", headers=h, params={"period": "last_month"})),
            ("forecast", c.get(f"{t}/forecast", headers=h)),
            ("goal status", c.get(f"{t}/goal-status", headers=h)),
            ("affordability 20000", c.post(f"{t}/affordability", headers=h, json={"amount_inr": "20000"})),
        ]:
            print(f"- {name}: {resp.status_code} {resp.text[:400]}")

        print("\n=== advisor answers ===")
        for q in QUESTIONS:
            t0 = time.time()
            r = c.post(f"{ADVISOR}/chat", headers=h, json={"message": q, "stream": False})
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"raw": r.text}
            print(f"\nQ: {q}\nstatus {r.status_code} in {time.time() - t0:.1f}s")
            print("A:", body.get("answer", json.dumps(body)))
            print("used_tools:", body.get("used_tools"), "| sources:", len(body.get("sources", [])))


if __name__ == "__main__":
    main()