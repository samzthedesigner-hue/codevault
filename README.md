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
