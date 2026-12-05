import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, AsyncMock
from app import main

def test_pending_worker_does_not_starve(monkeypatch):
    batches = [
        [SimpleNamespace(id=i, merchant="Shop", timestamp=datetime(2026, 1, 1)) for i in range(1, 21)],
        [SimpleNamespace(id=i, merchant="Shop", timestamp=datetime(2026, 1, 1)) for i in range(21, 26)]
    ]

    db = MagicMock()
    db.scalars.return_value.all.side_effect = batches

    session = MagicMock()
    session.__enter__.return_value = db

    monkeypatch.setattr(main, "SessionLocal", lambda: session)

    service = AsyncMock(side_effect=RuntimeError("Unavailable"))
    monkeypatch.setattr(main, "service", service)

    sleep = AsyncMock(side_effect=[None, asyncio.CancelledError()])
    monkeypatch.setattr(main.asyncio, "sleep", sleep)

    try:
        asyncio.run(main.retry_pending())
    except asyncio.CancelledError:
        pass

    assert service.await_count == 25
    assert db.commit.call_count == 25
    queries = db.scalars.call_args_list
    params = queries[1].args[0].compile().params
    assert 20 in params.values()
    assert all(t.reason.startswith("Pending review:") for batch in batches for t in batch)


def test_pending_worker_stops_after_three_failures(monkeypatch):
    transaction = SimpleNamespace(
        id=1,
        user_id=1,
        merchant="Shop",
        timestamp=datetime(2026, 1, 1),
        retry_count=0,
        status="pending_review",
        reason=None,
    )

    db = MagicMock()
    db.scalars.return_value.all.side_effect = [
        [transaction],
        [transaction],
        [transaction],
        [],
    ]

    session = MagicMock()
    session.__enter__.return_value = db
    monkeypatch.setattr(main, "SessionLocal", lambda: session)

    service = AsyncMock(side_effect=RuntimeError("Unavailable"))
    monkeypatch.setattr(main, "service", service)

    sleep = AsyncMock(side_effect=[
        None,
        None,
        None,
        asyncio.CancelledError(),
    ])
    monkeypatch.setattr(main.asyncio, "sleep", sleep)

    try:
        asyncio.run(main.retry_pending())
    except asyncio.CancelledError:
        pass

    assert service.await_count == 3
    assert db.commit.call_count == 3
    assert transaction.retry_count == 3
    assert transaction.status == "processing_failed"
    assert "Unavailable" in transaction.reason


def test_pending_worker_saves_fraud_label_and_metadata(monkeypatch):
    transaction = SimpleNamespace(
        id=1,
        user_id=1,
        merchant="Shop",
        timestamp=datetime(2026, 1, 1),
        category="Uncategorized",
        retry_count=0,
        status="pending_review",
        reason=None,
        score=None,
        fraud_label=None,
        risk_level=None,
        fraud_reasons=None,
        model_version=None,
    )

    db = MagicMock()
    db.scalars.return_value.all.side_effect = [
        [transaction],
        [transaction],
        [],
    ]
    session = MagicMock()
    session.__enter__.return_value = db
    monkeypatch.setattr(main, "SessionLocal", lambda: session)

    from app import fraud_adapter
    monkeypatch.setattr(fraud_adapter, "score_payload", lambda history: {"test": "payload"})

    service = AsyncMock(side_effect=[
        {"category": "Retail"},
        {
            "fraud_probability": 0.8,
            "risk_level": "HIGH",
            "reasons": ["Unusual transaction"],
            "model_version": "fraud_v2",
        },
    ])
    monkeypatch.setattr(main, "service", service)

    sleep = AsyncMock(side_effect=[None, asyncio.CancelledError()])
    monkeypatch.setattr(main.asyncio, "sleep", sleep)

    try:
        asyncio.run(main.retry_pending())
    except asyncio.CancelledError:
        pass

    assert transaction.status == "flagged"
    assert transaction.fraud_label is True
    assert transaction.risk_level == "HIGH"
    assert transaction.fraud_reasons == ["Unusual transaction"]
    assert transaction.model_version == "fraud_v2"
    assert float(transaction.score) == 0.8
