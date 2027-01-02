# CodeVault

CodeVault is a native Android source-code discovery, inspection, notebook and PDF-archiving application. The Android app is the only user interface; the backend exposes APIs, not a web dashboard.

## Fixed architecture

- **Cloudflare Workers Free plan — primary application backend:** all ordinary application traffic and APIs, authentication/device enrollment, federated repository search, repository tree listing, individual source-file retrieval, snippets, catalog reads, and coordination of Neon/D1 synchronization. The implementation must stay within Free-plan CPU, memory, request and subrequest limits. Do not require Workers Paid features.
- **Neon PostgreSQL — primary server database:** repository metadata, source-file metadata, collections, export history and transactional sync outbox.
- **Cloudflare D1 — edge mirror/read model and device registry:** stores SHA-256 hashes of enrolled device keys, receives bounded Neon outbox batches through a five-minute Cloudflare Cron Trigger, and serves the edge projection.
- **Android SQLite — local notebook database:** local snippet storage and offline notebook access.
- **Render Free service — PDF processor only:** accepts export requests only when forwarded by the authenticated Cloudflare gateway; performs source compilation into PDFs, page composition, PDF branding and ZIP packaging/delivery. Its public export routes reject requests without the shared gateway secret. It must not own authentication, general application APIs, repository search/browsing, snippets, or database synchronization. Android must never call Render directly.

## Source discovery and inspection

Search providers currently wired into the application include GitHub, GitLab, Codeberg, Hugging Face Models/Spaces and Software Heritage. Hugging Face Datasets are deliberately excluded from code repository discovery and PDF source archives. Public repository search does not require paid provider tokens. GitHub browsing can use the configured read-only repository token; Hugging Face token support is for authorized gated/private resources.

The in-app repository browser separates actual source files from descriptions and promotional README material. Its categories are Source, Config, Docs, Assets, Other and All. Opening a file retrieves its content for in-app reading; copying selected or all source files copies code content rather than repository descriptions. Dataset records and samples must not be mislabeled as ordinary repository source files.


## Public database read API for external agents (including Gaifia)

The Cloudflare Worker exposes an unauthenticated, **GET-only, read-only** API so Gaifia and other external agents can discover and read indexed public source-code files stored by CodeVault. Gaifia must call these HTTPS routes; it must not connect directly to Neon credentials or D1 credentials.

Base URL: `https://codevault-edge.samzthedesigner.workers.dev/api/public/v1`

### Routes

- `GET /health` — API status.
- `GET /repositories?q=term&platform=github&language=Python&limit=25&offset=0` — public repository metadata from Neon.
- `GET /source-files?q=term&platform=github&language=Python&limit=25&offset=0` — indexed public source-file metadata, including the stable CodeVault `id`.
- `GET /source-files/{id}/content` — retrieve the full stored source-code text from **Neon PostgreSQL** (up to 300 KB).
- `GET /source-files/{id}` — backward-compatible alias for the Neon content endpoint.
- `GET /mirror/source-files/{id}/content` — retrieve the synchronized **Cloudflare D1** edge-mirror copy (up to 8 KB; `content_truncated` reports when the mirror holds only a preview).
- `GET /openapi.json` — machine-readable OpenAPI 3.1 contract, including response schemas.

### Gaifia read sequence

1. Call `GET /source-files?q=...` and follow `pagination.next_offset` while it is not null.
2. Select a record and retain its `id`, `platform`, `repository_name` and `path`.
3. Call `GET /source-files/{id}/content` to read the primary, full-content record from Neon.
4. Optionally call `GET /mirror/source-files/{id}/content` to inspect the D1 mirror copy and compare synchronization state. D1 is a bounded edge preview, not the canonical full-content source.
5. Treat `content_truncated: true` as an explicit signal that the returned content is incomplete.

### Source-file content response

Successful content reads return this stable envelope:

```json
{
  "data": {
    "id": "stable-codevault-source-file-id",
    "platform": "github",
    "repository_name": "owner/repository",
    "path": "src/example.py",
    "filename": "example.py",
    "language": "Python",
    "extension": ".py",
    "size_bytes": 1200,
    "sha": "source-content-hash",
    "source_url": "https://...",
    "raw_url": "https://...",
    "content": "print('hello')",
    "content_encoding": "utf-8",
    "content_bytes": 1200,
    "returned_bytes": 1200,
    "content_truncated": false,
    "database": "neon_postgresql"
  },
  "meta": {
    "api_version": "1.1.0",
    "read_only": true,
    "database": "neon_postgresql",
    "content_limit_bytes": 300000
  }
}
```

The D1 mirror response uses the same fields and sets `database` to `cloudflare_d1` and `content_limit_bytes` to `8000`.

No API key or bearer token is required for this public-data API. CORS permits browser applications from any origin. Results are paginated; `limit` is capped at 100. The API exposes only public GitHub, GitLab, Codeberg and Software Heritage source-file records. It does not expose private notebook snippets, credentials, device tokens, export archives, arbitrary SQL or private user data. Hugging Face content is excluded because datasets/models may be gated or private.

**Important:** Gaifia gets access through these narrowly scoped API routes, not direct database credentials. All endpoints are read-only; no insert, update, delete, SQL execution or schema access is provided.

## Notebook

The local notebook supports creating, editing, searching, deleting, copying, importing and exporting snippets. The local server mirror contains actual source-file contents and saved code only; repository descriptions, README/documentation, dataset rows and database metadata are not presented as source code. Mirror retrieval is paginated and stale local mirror records are pruned only after a complete successful sync. Local notebook access remains available offline. When the Cloudflare service is available, authenticated changes synchronize through Neon and D1.

## PDF archive workflow

1. Search and select up to **50 repositories**.
2. Inspect supported text source files and eligible code-bearing dataset samples.
3. Deduplicate identical content.
4. Compile numbered PDFs (50 entries per PDF by default; supported batch sizes are configurable).
5. Package the generated PDFs into one ZIP.
6. Retain export history and completed archives in Neon so downloads survive Render restarts.

Only this PDF workflow is routed from Cloudflare to Render.

## Deployment and plan constraints

- Cloudflare Workers must remain on the **Free plan**. Optimize the Worker rather than requiring a paid upgrade.
- Render remains on its existing **Free plan** and is reserved exclusively for PDF processing.
- GitHub Actions deploys the Worker and Android APK and configures the Render PDF processor. The Worker uses a five-minute Cron Trigger and bounded outbox batches to synchronize Neon to D1 within Free-plan constraints.
- The Android release APK must remain at or below **150 MB**.
- Secrets belong in GitHub Actions or the relevant provider's secret store; never print or commit secret values.
- The production app API is authenticated. The health endpoint is available for deployment checks.
- Keep the Android app native and in-app; do not hand users off to external repository websites to inspect source.

## Local development

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env
    uvicorn app.main:app --reload

The Render process is intentionally restricted to /health and /api/exports*. All normal application endpoints belong to the Cloudflare Worker.
