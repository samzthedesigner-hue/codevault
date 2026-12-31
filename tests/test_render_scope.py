import asyncio
import httpx
from app.main import app

def test_render_exposes_only_pdf_routes_and_health():
    paths = {route.path for route in app.routes}
    assert "/health" in paths
    assert "/api/exports" in paths
    assert all(path.startswith("/api/exports") or path == "/health" for path in paths)

def test_render_delegates_application_authentication_to_cloudflare():
    async def exercise():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Render is a PDF-only processor; Cloudflare authenticates the app before proxying.
            forwarded = await client.post(
                "/api/exports",
                json={"repositories": [{"full_name": "demo/repo"}]},
            )
            # The request reaches the PDF route; isolated tests have no connected Neon pool.
            assert forwarded.status_code == 503
            non_pdf = await client.get("/api/search")
            assert non_pdf.status_code == 404

    asyncio.run(exercise())
