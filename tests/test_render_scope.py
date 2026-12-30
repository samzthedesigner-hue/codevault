import asyncio
import httpx
from app.main import app
from app.config import settings

def test_render_exposes_only_pdf_routes_and_health():
    paths = {route.path for route in app.routes}
    assert "/health" in paths
    assert "/api/exports" in paths
    assert all(path.startswith("/api/exports") or path == "/health" for path in paths)

def test_render_requires_cloudflare_gateway_for_pdf_requests(monkeypatch):
    monkeypatch.setattr(settings, "app_access_password", "test-gateway-secret")

    async def exercise():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            blocked = await client.post("/api/exports", json={"repositories": [{"full_name": "demo/repo"}]})
            assert blocked.status_code == 401
            forwarded = await client.post(
                "/api/exports",
                headers={"X-CodeVault-PDF-Gateway": "test-gateway-secret"},
                json={"repositories": [{"full_name": "demo/repo"}]},
            )
            # Authentication passed; the endpoint then reports unavailable DB in this isolated test.
            assert forwarded.status_code == 503
            non_pdf = await client.get("/api/search")
            assert non_pdf.status_code == 404

    asyncio.run(exercise())
