"""Loopback-only full auth and Command Center fixture. Never use real credentials."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
OWNER, OTHER = "fixture_owner", "fixture_other"
# An intentionally public test-only password; no real user or data.
FIXTURE_PASSWORD = "Quickly-fixture-only-27"
LAB_HOST = "fixturelab" + "0" * 10 + ".supabase.co"
CRM_HOST = "fixturecrm" + "0" * 10 + ".supabase.co"
LAB = "/api/command-center/profilfoto/daily"
CRM = "/api/command-center/crm/snapshot"
QUICK = "/api/command-center/quickly/dispatches"
ACCESS = "/api/command-center/access"


def block_non_loopback():
    real_address, real_connect, real_connect_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex

    def ensure(host):
        if host is None or host == "localhost":
            return
        try:
            if ipaddress.ip_address(host).is_loopback:
                return
        except ValueError:
            pass
        raise OSError("Quickly fixture forbids non-loopback network traffic")

    def getaddrinfo(host, *args, **kwargs):
        ensure(host)
        return real_address(host, *args, **kwargs)

    def connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            ensure(address[0])
        return real_connect(sock, address)

    def connect_ex(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            ensure(address[0])
        return real_connect_ex(sock, address)

    socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex = getaddrinfo, connect, connect_ex


def configure(db: Path, providers: bool):
    if (ROOT / ".env").exists() or (Path.cwd() / ".env").exists():
        raise SystemExit("Use a fresh checkout without a .env file.")
    from cryptography.fernet import Fernet

    # Start with a minimal process environment, never inheriting provider
    # credentials or unrelated app/server configuration into this harness.
    for name in tuple(os.environ):
        if name not in {"PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "PYTHONDONTWRITEBYTECODE"}:
            del os.environ[name]
    url = f"sqlite+aiosqlite:///{db}"
    os.environ.update({
        "PYTHON_DOTENV_DISABLED": "1",
        "DATABASE_URL": url, "TEST_DATABASE_URL": url, "TEST_MODE": "false",
        "QUICKLY_SECRET_KEY": secrets.token_urlsafe(64),
        "QUICKLY_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
        "COMMAND_CENTER_OWNER_ID": "7",
        "COMMAND_CENTER_LAB_SUPABASE_URL": "https://" + LAB_HOST if providers else "",
        "COMMAND_CENTER_LAB_PUBLISHABLE_KEY": "sb_publishable_SyntheticLab" if providers else "",
        "COMMAND_CENTER_CRM_SUPABASE_URL": "https://" + CRM_HOST if providers else "",
        "COMMAND_CENTER_CRM_PUBLISHABLE_KEY": "sb_publishable_SyntheticCrm" if providers else "",
        "COMMAND_CENTER_QUICKLY_CAMPAIGN_IDS": "10" if providers else "",
    })


async def seed():
    from app.auth import hash_password
    from app.database import AsyncSessionLocal, Base, engine
    from app.models import Campaign, EmailLog, Inbox, Lead, User

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with AsyncSessionLocal() as db:
        db.add_all([
            User(id=7, username=OWNER, email="owner@fixture.invalid", role="admin", is_active=True,
                 password_hash=hash_password(FIXTURE_PASSWORD)),
            User(id=8, username=OTHER, email="other@fixture.invalid", role="admin", is_active=True,
                 password_hash=hash_password(FIXTURE_PASSWORD)),
            Campaign(id=10, name="Synthetic allowed", paused=True),
            Campaign(id=20, name="Synthetic excluded", paused=True),
            Inbox(id=1, email="inbox@fixture.invalid"),
            Lead(id=1, email="lead@fixture.invalid"),
        ])
        await db.flush()
        db.add_all([
            EmailLog(lead_id=1, campaign_id=campaign, inbox_id=1,
                     sent_at=now - timedelta(minutes=age), message_id=mid)
            for campaign, age, mid in [(10, 5, "fixture-1"), (10, 30, "fixture-2"),
                                       (10, 300, "fixture-3"), (10, 420, "fixture-old"),
                                       (10, 5, None), (10, 10, " \t "), (20, 5, "fixture-other")]
        ])
        await db.commit()
    await engine.dispose()


def create_app():
    import httpx
    from fastapi import FastAPI, Request
    from fastapi.responses import FileResponse, JSONResponse
    from fastapi.staticfiles import StaticFiles
    from app.routers import auth, command_center

    app = FastAPI(title="Quickly local owner fixture", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.fixture_calls = []
    app.state.fixture_single_failure = None
    app.include_router(auth.router)
    app.include_router(command_center.router)

    def fake_upstream(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        assert request.method == "POST"
        if host == LAB_HOST:
            assert request.url.path == "/rest/v1/rpc/lab_clicks_daily"
            assert request.headers.get("Prefer") == "count=exact"
            assert request.headers.get("apikey") == "sb_publishable_SyntheticLab"
            assert request.url.params.get("limit") == "1001" and json.loads(request.content) == {"p_days":9}
            today = datetime.now(ZoneInfo("Europe/Berlin")).date()
            rows = [{"day": (today - timedelta(days=7-i)).isoformat(), "is_utm": True,
                     "clicks": n, "source":"synthetic-only","medium":"synthetic-only","campaign":"synthetic-only"}
                    for i,n in enumerate([4,7,0,9,3,11,2])]
            app.state.fixture_calls.append("lab")
            if app.state.fixture_single_failure == "lab":
                return httpx.Response(503)
            return httpx.Response(200, headers={"Content-Range":"0-6/7"}, json=rows)
        if host == CRM_HOST:
            assert request.url.path == "/rest/v1/rpc/profilfoto_lab_get_deal_summary"
            assert request.headers.get("apikey") == "sb_publishable_SyntheticCrm" and json.loads(request.content) == {}
            app.state.fixture_calls.append("crm")
            status = 206 if app.state.fixture_single_failure == "crm" else 200
            return httpx.Response(status, json=[{"open_count":8,"won_count":3}])
        raise AssertionError("Unexpected upstream host in fixture")

    def client(**kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(fake_upstream), trust_env=False, **kwargs)

    # Only external transport is synthetic. Authentication, DB, SQL, response
    # validation and feature router dependencies are the real repository code.
    command_center.httpx = SimpleNamespace(AsyncClient=client, HTTPError=httpx.HTTPError)

    allowed_writes = {"/api/auth/login", "/api/auth/refresh", "/api/auth/logout", "/api/settings/known-ips/heartbeat"}
    allowed_auth_reads = {"/api/auth/me", "/api/auth/setup-status"}

    @app.middleware("http")
    async def lock_to_read_fixture(request: Request, call_next):
        path, method = request.url.path, request.method
        if ((method not in ("GET", "HEAD") and not (method == "POST" and path in allowed_writes))
            or (path.startswith("/api/auth/") and path not in allowed_auth_reads and path not in allowed_writes)):
            return JSONResponse({"detail":"Blocked by local fixture"}, status_code=404)
        return await call_next(request)

    # These are inert shell fixtures for browser login/navigation, not any of
    # the three tested APIs. No send, setup, backup or scheduler routes mounted.
    @app.post("/api/settings/known-ips/heartbeat")
    async def no_op_heartbeat():
        return {}

    @app.get("/api/campaigns")
    @app.get("/api/analytics/daily")
    async def empty_list():
        return []

    @app.get("/api/mobile/replies")
    async def empty_replies():
        return {"items":[]}

    @app.get("/api/mobile/push/config")
    async def empty_push():
        return {"configured":False,"public_key":None,"telegram_available":False,"devices":0,
                "settings":{"enabled":False,"include_auto":False,"telegram":False}}

    dist = ROOT / "frontend" / "dist"
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="fixture-assets")
        for path in ("/", "/login", "/analytics", "/settings", "/command-center",
                     "/m/replies", "/m/settings", "/m/overview"):
            app.add_api_route(path, lambda: FileResponse(dist / "index.html", headers={"Cache-Control":"no-store"}), methods=["GET"],
                              include_in_schema=False)
        app.add_api_route("/darkmode-init.js", lambda: FileResponse(dist / "darkmode-init.js"), methods=["GET"], include_in_schema=False)
    return app


@contextmanager
def serve(working: Path, port: int, providers: bool):
    import uvicorn
    configure(working / "fixture.sqlite3", providers)
    asyncio.run(seed())
    app = create_app()
    cert, key = working / "cert.pem", working / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048",
                    "-keyout", str(key), "-out", str(cert), "-days", "1",
                    "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))
        bound = sock.getsockname()[1]
        cfg = uvicorn.Config(app, host="127.0.0.1", port=bound, ssl_certfile=str(cert), ssl_keyfile=str(key),
                             access_log=False, lifespan="off", log_level="warning")
        server = uvicorn.Server(cfg)
        thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
        thread.start()
        for _ in range(250):
            if server.started:
                break
            if not thread.is_alive():
                raise RuntimeError("Fixture server did not start")
            time.sleep(.02)
        else:
            raise TimeoutError("Fixture server startup timed out")
        try:
            yield f"https://127.0.0.1:{bound}", cert, app
        finally:
            server.should_exit = True
            thread.join(10)


def run_checks(origin, cert, app, providers):
    import httpx

    tls = ssl.create_default_context(cafile=str(cert))

    def checked(r, status):
        assert r.status_code == status, (r.request.method, r.request.url.path, r.status_code)
        return r

    paths = (ACCESS, LAB, CRM, QUICK + "?hours=4", QUICK + "?hours=6")
    with httpx.Client(base_url=origin, verify=tls, trust_env=False) as owner, \
         httpx.Client(base_url=origin, verify=tls, trust_env=False) as other, \
         httpx.Client(base_url=origin, verify=tls, trust_env=False) as anon:
        for path in paths:
            checked(anon.get(path),401)
        for c, name in [(owner,OWNER),(other,OTHER)]:
            login = checked(c.post("/api/auth/login", json={"username":name,"password":FIXTURE_PASSWORD}),200)
            cookies = login.headers.get_list("set-cookie")
            assert len(cookies)==2 and all("Secure" in s and "HttpOnly" in s and "SameSite=lax" in s for s in cookies)
            new_access = checked(c.post("/api/auth/refresh"),200).json()["access_token"]
            c.headers["Authorization"] = "Bearer " + new_access
            assert checked(c.get("/api/auth/me"),200).json()["username"] == name
        for path in paths:
            checked(other.get(path),404)
        assert not app.state.fixture_calls
        results = []
        for path in paths:
            r = checked(owner.get(path),200)
            assert r.headers.get("Cache-Control") == "private, no-store"
            results.append(r.json())
        assert results[0] == {"allowed":True}
        if providers:
            assert results[1]["status"] == "fresh" and results[1]["value"] == 36
            points = results[1]["series"]["utm_closed_days"]
            assert len(points) == 7 and sum(p["value"] for p in points) == 36
            assert results[2]["metrics"] == {"open_count":8,"won_count":3}
            assert [r["value"] for r in results[3:]] == [2,3]
            assert app.state.fixture_calls == ["lab","crm"]
            for failed, path, healthy in (("lab", LAB, CRM), ("crm", CRM, LAB)):
                app.state.fixture_single_failure = failed
                try:
                    error = checked(owner.get(path),200)
                    assert error.headers.get("Cache-Control") == "private, no-store"
                    body = error.json()
                    assert body["status"] == "error" and body.get("value", body.get("metrics")) is None
                    assert "series" not in body
                    assert checked(owner.get(healthy),200).json()["status"] == "fresh"
                    assert checked(owner.get(QUICK + "?hours=4"),200).json()["value"] == 2
                    checked(other.get(path),404)
                    checked(anon.get(path),401)
                finally:
                    app.state.fixture_single_failure = None
                assert checked(owner.get(path),200).json()["status"] == "fresh"
        else:
            assert all(r["status"]=="disconnected" and (r.get("value", r.get("metrics")) is None) and "series" not in r for r in results[1:])
            assert not app.state.fixture_calls
        for path in ("/api/unibox/send", "/api/campaigns", "/api/mobile/push/test", "/api/auth/register"):
            checked(owner.post(path,json={}),404)
        assert checked(owner.get(ACCESS),200).json() == {"allowed":True}
        checked(owner.post("/api/auth/logout"),200)
        owner.headers.pop("Authorization")
        checked(owner.post("/api/auth/refresh"),401)
        for path in paths:
            checked(owner.get(path),401)
    label = "providers enabled" if providers else "providers absent"
    print(f"{label}: genuine login+refresh and owner bounds pass; other admin=404, anonymous=401; "
          "owner providers=200 and no-store; sends blocked; logout suppresses cookie session.", flush=True)


def main():
    if not __debug__:
        raise SystemExit("Run fixture without Python -O so assertions are active.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true", help="keep the fixture reachable on Dot loopback for browser QA")
    parser.add_argument("--providers-off", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    block_non_loopback()
    sys.path.insert(0,str(ROOT))
    with tempfile.TemporaryDirectory(prefix="quickly-owner-fixture-") as dirname:
        with serve(Path(dirname),args.port,not args.providers_off) as (origin,cert,app):
            run_checks(origin,cert,app,not args.providers_off)
            with sqlite3.connect(Path(dirname) / "fixture.sqlite3") as db:
                assert db.execute("select count(*) from email_log").fetchone() == (7,)
                assert db.execute("select count(*) from queue_slot").fetchone() == (0,)
            if args.serve:
                print(f"FIXTURE_READY {origin}",flush=True)
                try:
                    while True:
                        time.sleep(1)
                except KeyboardInterrupt:
                    pass


if __name__ == "__main__":
    main()
