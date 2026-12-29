# CodeVault

Universal open-source source-code discovery and automatic PDF archiver.

## Architecture

- Cloudflare Workers + D1: edge API and read-optimized metadata projection. Cloudflare credentials and D1 identifiers remain owner-configured secrets/placeholders.
- Render: Python/FastAPI application and PDF compilation.
- Neon PostgreSQL: dedicated primary application database, project codevault-core, database codevault. D1 is a derived edge read model, not a competing write-primary. The transactional outbox is the planned synchronization source.
- Federated discovery: GitHub, GitLab, Hugging Face datasets/models, Codeberg and Software Heritage search adapters.
- Automatic export: inspect selected repositories, detect each source file's language, mirror eligible text files, then compile exactly 50 entries per PDF by default. The final PDF may contain fewer than 50.

## Run locally

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env
    uvicorn app.main:app --reload

Open http://127.0.0.1:8000.

## Environment

Set secrets in hosting-provider secret storage, never in Git:
- DATABASE_URL: Neon PostgreSQL connection string.
- APP_ACCESS_USERNAME and APP_ACCESS_PASSWORD: required by the production container to protect the personal dashboard.\n- APP_SIGNING_KEY: reserved for signed sessions/download manifests; keep it in Render secret storage, never Git.
- GITHUB_TOKEN, GITLAB_TOKEN, HF_TOKEN, CODEBERG_TOKEN: optional provider tokens.
- CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID, D1_DATABASE_ID: owner-configured.

## Signing key safety

CI creates a short-lived test signing key in the runner's temporary directory and deletes it. A private signing key must not be committed to this public repository, even temporarily: removing the file does not remove the secret from Git history. A production key belongs in Render/GitHub secret storage.

## Current implementation status

- Federated repository and Hugging Face dataset/model discovery is implemented.
- Selected repository source-file discovery and mixed-language 50-entry PDF batching are implemented for GitHub, GitLab, Codeberg and Hugging Face repository trees.\n- Hugging Face dataset export reads up to 100 rows from supported Dataset Viewer splits and extracts code-bearing fields; this uses the official rows API and falls back to repository-file scanning when the viewer cannot serve the dataset.
- A minimal dashboard, ZIP download, health endpoint and CI workflow are present.
- Neon schema and connection integration are present; configure DATABASE_URL in Render before persistent job and discovery records become active.\n- Production HTTP Basic access protection is enabled; APP_ACCESS_PASSWORD must be set in Render before the dashboard routes are served.
- Cloudflare Worker/D1 schema scaffolding is present; create the D1 database and add its ID/token/account ID before deploying the edge Worker.
- Hugging Face dataset rows are sampled through the Dataset Viewer where Parquet exports are available; gated/private datasets still require a user token and unsupported datasets may not expose rows.
- Search providers and upstream APIs have rate limits; Software Heritage archive snapshot file extraction is not yet implemented.
- Export artifacts currently use temporary Render filesystem storage and in-process jobs. Durable job execution and object storage are the next hardening stage.

## Licensing

The exporter preserves source URLs and any licence identifier available in repository metadata. Open-source licences still govern reuse and redistribution.
