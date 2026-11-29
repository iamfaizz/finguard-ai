
"""CP-5.6: time to first streamed token (target: under 3 s on the demo laptop).

Needs the backend (login), the advisor (streaming /chat) and the demo user from scripts.e2e_demo.
    python -m scripts.ttft
Writes reports/advisor/ttft.md. The FIRST run of each question can include model warm-up, so every run is shown.
"""
import json
import os
import statistics
import time
from pathlib import Path

import httpx

BACKEND = os.getenv("BACKEND", "http://127.0.0.1:8000")
ADVISOR = os.getenv("ADVISOR", "http://127.0.0.1:8003")
EMAIL, PASSWORD = "demo@finguard.test", "DemoPass123!"
RUNS = int(os.getenv("RUNS", "4"))
QUESTIONS = [
    ("general (retrieval only)", "What is Section 80C?"),
    ("personal (tools + retrieval)", "Can I afford a 20,000 rupee phone this month?"),
]
TARGET_S = 3.0


def login(c: httpx.Client) -> str:
    r = c.post(
        f"{BACKEND}/auth/register",
        json={"email": EMAIL, "password": PASSWORD},
    )
    if r.status_code == 409:
        r = c.post(
            f"{BACKEND}/auth/login",
            json={"email": EMAIL, "password": PASSWORD},
        )
    r.raise_for_status()
    return r.json()["access_token"]


def one_run(c: httpx.Client, token: str, question: str) -> tuple[float, float]:
    t0 = time.perf_counter()
    first = None

    with c.stream(
        "POST",
        f"{ADVISOR}/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": question, "stream": True},
    ) as r:
        if r.status_code != 200:
            body = r.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"/chat returned {r.status_code}: {body[:1000]}"
            )

        event_name = None
        data_lines = []

        for line in r.iter_lines():
            # An empty line marks the end of an SSE event.
            if not line:
                if event_name == "error":
                    payload = "\n".join(data_lines)
                    raise RuntimeError(
                        f"Advisor sent an error event. Payload: {payload or '<empty>'}"
                    )

                if event_name == "token" and first is None:
                    first = time.perf_counter() - t0

                if event_name == "done":
                    break

                event_name = None
                data_lines = []
                continue

            if line.startswith("event:"):
                event_name = line[len("event:"):].strip()

            elif line.startswith("data:"):
                data_lines.append(line[len("data:"):].strip())

        # Handle an event that ends at EOF without a final blank line.
        if event_name == "error":
            payload = "\n".join(data_lines)
            raise RuntimeError(
                f"Advisor sent an error event. Payload: {payload or '<empty>'}"
            )

        if event_name == "token" and first is None:
            first = time.perf_counter() - t0

    if first is None:
        first = time.perf_counter() - t0  # refusals/short answers may have no token event

    return first, time.perf_counter() - t0


def main() -> None:
    rows, summaries = [], []

    with httpx.Client(timeout=120) as c:
        token = login(c)

        for label, question in QUESTIONS:
            firsts = []

            for i in range(1, RUNS + 1):
                try:
                    first, total = one_run(c, token, question)
                except Exception as exc:
                    print(f"{label} run {i}: FAILED - {exc}")
                    raise

                firsts.append(first)
                rows.append((label, i, first, total))

                print(
                    f"{label} run {i}: "
                    f"first token {first:.2f}s, full answer {total:.2f}s"
                )
                time.sleep(0.5)

            summaries.append(
                (label, statistics.median(firsts), max(firsts))
            )

    out = Path(__file__).resolve().parents[2] / "reports" / "advisor"
    out.mkdir(parents=True, exist_ok=True)

    md = [
        "# Advisor time to first token (CP-5.6)",
        "",
        f"Target: under {TARGET_S:.0f} s. Provider/model are set in .env.",
        "",
        "| question | run | first token (s) | full answer (s) |",
        "|---|---|---|---|",
    ]

    md += [
        f"| {label} | {i} | {first:.2f} | {total:.2f} |"
        for label, i, first, total in rows
    ]

    md += [
        "",
        "| question | median first token (s) | worst (s) | meets target |",
        "|---|---|---|---|",
    ]

    md += [
        f"| {label} | {median:.2f} | {worst:.2f} | "
        f"{'yes' if worst < TARGET_S else 'no'} |"
        for label, median, worst in summaries
    ]

    report_path = out / "ttft.md"
    report_path.write_text("\n".join(md) + "\n", encoding="utf-8")

    print(f"\nsaved {report_path}")


if __name__ == "__main__":
    main()
