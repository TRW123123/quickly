# Local owner-auth fixture

Use a fresh disposable checkout without a .env file. This is not a deployment or a sign-in path for real accounts. It uses repository authentication/JWT routes, actual Command Center endpoints and SQLite-backed Quickly dispatch SQL. Lab and CRM requests are intercepted in-process with synthetic aggregates. Non-feature UI support endpoints are inert fixture stubs. The scheduler, protected send/write endpoints, and real network access are unavailable.

Requirements: Python 3.11+, OpenSSL, and Node/npm only for optional browser QA. In a throwaway virtual environment install:
```sh
python -m venv .venv-fixture
.venv-fixture/bin/pip install fastapi uvicorn sqlalchemy aiosqlite bcrypt 'python-jose[cryptography]' httpx python-multipart python-dotenv
```

Run both actual HTTPS loopback checks:
```sh
.venv-fixture/bin/python scripts/quickly_owner_fixture.py
.venv-fixture/bin/python scripts/quickly_owner_fixture.py --providers-off
```

For browser QA first build the normal frontend with `cd frontend && npm ci && npm run build`. From the repository directory, run `.venv-fixture/bin/python scripts/quickly_owner_fixture.py --serve --port 18443`. Use the printed loopback HTTPS URL. The certificate is temporary and self-signed; accept it only for this isolated fixture. The synthetic user names and test-only password are defined at the top of the script. The run creates a fresh local database, signer and TLS certificate, does not mount the public preview, and does not copy values from any real service. Exit with Ctrl+C to clean up.

Passing evidence: real owner sign-in and refresh; private/no-store reads on the three metrics modules; valid alternate administrator blocked; no-cookie access blocked; source configuration absent yields null/disconnected; sending/setup endpoints blocked; no queue rows or new mail records. This does not demonstrate a real provider connection, shared-host deployment, or the installed mobile app. The fixture verifies logout clears cookie sessions; it does not claim that a previously copied bearer is revoked.
