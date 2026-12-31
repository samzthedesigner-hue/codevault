import asyncio
import json
from app import db as database


class FakeConnection:
    def __init__(self):
        self.executed = []

    async def fetchval(self, query, *args):
        return "repo-id"

    async def fetchrow(self, query, *args):
        assert "RETURNING id::text" in query
        return {"id": "source-file-id"}

    async def execute(self, query, *args):
        self.executed.append((query, args))


class FakeAcquire:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakePool:
    def __init__(self):
        self.connection = FakeConnection()

    def acquire(self):
        return FakeAcquire(self.connection)


def test_pdf_source_records_enqueue_d1_projection_events(monkeypatch):
    pool = FakePool()
    monkeypatch.setattr(database, "_pool", pool)
    monkeypatch.setattr(pool.connection, "transaction", lambda: FakeTransaction(), raising=False)

    async def exercise():
        await database.save_export_entries(
            "00000000-0000-0000-0000-000000000001",
            [{
                "platform": "github",
                "repository": "example/project",
                "path": "src/main.py",
                "language": "Python",
                "size": 15,
                "sha": "abc123",
                "raw_url": "https://raw.example/main.py",
                "source_url": "https://example/project/blob/main/src/main.py",
                "record_kind": "file",
                "content": "print('hello')",
            }],
            [],
            50,
        )

    asyncio.run(exercise())
    events = [
        args for query, args in pool.connection.executed
        if "INSERT INTO sync_outbox" in query
    ]
    assert len(events) == 1
    entity_id, payload_json = events[0]
    assert entity_id == "source-file-id"
    payload = json.loads(payload_json)
    assert payload["platform"] == "github"
    assert payload["repository_name"] == "example/project"
    assert payload["path"] == "src/main.py"
    assert payload["content"] == "print('hello')"
