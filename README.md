# CodeVault

A personal, federated open-source application-source discovery and archiving workspace.

## Architecture

- **Render:** FastAPI application, repository inspection, source mirroring, PDF compilation and ZIP delivery.
- **Neon PostgreSQL:** primary application database for repositories, source-file metadata, collections, export history and the transactional sync outbox. Completed ZIP archives are persisted in PostgreSQL so downloads survive a Render restart.
- **Cloudflare Workers + D1:** edge API and derived repository read model. D1 is not the primary write database.
- **Public source providers:** GitHub, GitLab, Codeberg and Software Heritage use their public interfaces without personal access tokens. Hugging Face discovery and authorized/gated dataset access can use an HF token.

## Main workflow

1. Search selected source providers by application, framework, capability or language.
2. Select one or more repositories/datasets.
3. Inspect source trees, identify supported text-code files and detect their languages.
4. Deduplicate identical source contents across selected repositories.
5. Compile the combined entries into numbered PDFs (50 entries per PDF by default; configurable batch sizes are supported).
6. Download all generated PDF batches in one ZIP.
7. Review prior exports and download completed archives after service restarts.

Hugging Face dataset extraction scans supported Dataset Viewer configurations and splits, paging through code-bearing rows. Repository-tree mirroring supports GitHub, GitLab, Codeberg and Hugging Face; GitHub's truncated recursive trees use a directory-walk fallback. Software Heritage search results can be resolved through archived snapshots.

## Local development

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env
    uvicorn app.main:app --reload

Open http://127.0.0.1:8000.

## Runtime configuration

Set secrets in provider secret storage; never commit secret values:
- DATABASE_URL: Neon PostgreSQL connection string.
- HF_TOKEN: optional Hugging Face token for gated/private datasets you are authorized to access.
- D1_WORKER_URL: deployed Cloudflare Worker URL.
- SYNC_SECRET: shared secret used by Render's transactional outbox sync and the Cloudflare Worker.
- APP_ACCESS_USERNAME and APP_ACCESS_PASSWORD: personal dashboard HTTP Basic authentication.

GitHub, GitLab and Codeberg public search/mirroring do not require personal access tokens. Cloudflare deployment credentials belong in GitHub Actions, not the Render runtime.

## Deployment and security

GitHub Actions is the deployment control plane. Provider tokens and database credentials belong in GitHub Actions Secrets. Never commit Render API keys, Cloudflare tokens, Hugging Face tokens, database URLs, passwords or signing material. The production dashboard is protected by HTTP Basic authentication; /health remains available for deployment health checks.

## Licensing

CodeVault retains source URLs and any available licence metadata. Each source repository's licence governs reuse and redistribution.
