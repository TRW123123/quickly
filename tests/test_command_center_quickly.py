from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.auth import get_current_user
from app.database import get_db
from app.command_center_quickly import campaign_allowlist, dispatch_statement, utc_window
from app.models import Campaign, EmailLog
from app.routers import command_center


class DispatchTest(unittest.TestCase):
    def test_explicit_config_fails_closed(self):
        for raw in ("", "1,A", "0", "1, 2", "1,1", "2147483648", "1,", "-1"):
            self.assertEqual(campaign_allowlist(raw), ())
        self.assertEqual(campaign_allowlist("1,2"), (1, 2))

    def test_sql_coverage_confirmed_message_id_and_half_open_utc(self):
        now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
        start, end = utc_window(4, now)
        with self.assertRaises(ValueError):
            utc_window(5, now)
        self.assertEqual(start.isoformat(), "2026-12-17T08:00:00")
        db = create_engine("sqlite://")
        Campaign.__table__.create(db)
        EmailLog.__table__.create(db)
        with db.begin() as conn:
            conn.execute(Campaign.__table__.insert(), [{"id": 1, "name": "fixture a"}, {"id": 2, "name": "fixture b"}])
            conn.execute(EmailLog.__table__.insert(), [
                {"campaign_id": 1, "lead_id": 1, "sent_at": stamp, "message_id": msg}
                for stamp, msg in [
                    (start, "confirmed"), (end, "outside"), (start, ""), (start, " \t\r\n "),
                    (start, None), (datetime(2026, 12, 17, 7, 59, 59), "outside"),
                ]
            ])
            conn.execute(EmailLog.__table__.insert(), {"campaign_id": 2, "lead_id": 1, "sent_at": start, "message_id":"other"})
            self.assertEqual(tuple(conn.execute(dispatch_statement((1,), start, end)).one()), (1, 1))
            self.assertEqual(tuple(conn.execute(dispatch_statement((1, 2), start, end)).one()), (2, 2))
            self.assertEqual(tuple(conn.execute(dispatch_statement((3,), start, end)).one()), (0, 0))
            later_start, later_end = utc_window(4, datetime(2026, 12, 18, 12, tzinfo=timezone.utc))
            self.assertEqual(tuple(conn.execute(dispatch_statement((1,), later_start, later_end)).one()), (1, 0))

    def test_owner_scope_and_covered_zero_http(self):
        app = FastAPI()
        app.include_router(command_center.router)
        def identity(req: Request):
            if not req.headers.get("authorization"):
                raise HTTPException(401)
            return SimpleNamespace(id=int(req.headers.get("x-test-user", "7")))
        db = SimpleNamespace(execute=AsyncMock())
        app.dependency_overrides[get_current_user] = identity
        app.dependency_overrides[get_db] = lambda: db
        client = TestClient(app)
        path = "/api/command-center/quickly/dispatches?hours=4"
        jwt = {"Authorization": "Bearer a.b.c"}
        with patch.dict("os.environ", {"COMMAND_CENTER_OWNER_ID": "7"}, clear=True):
            self.assertEqual(client.get(path).status_code, 401)
            self.assertEqual(client.get(path, headers={**jwt, "X-Test-User":"8"}).status_code,404)
            self.assertEqual(client.get(path,headers=jwt).json(),{"status":"disconnected","value":None})
            db.execute.assert_not_awaited()
        env={"COMMAND_CENTER_OWNER_ID":"7","COMMAND_CENTER_QUICKLY_CAMPAIGN_IDS":"1"}
        with patch.dict("os.environ", env, clear=True), patch.object(command_center.settings,"test_mode",False), patch.object(command_center,"offset_days",return_value=0):
            db.execute.return_value=SimpleNamespace(one=lambda:(1,0))
            r=client.get(path,headers=jwt)
            self.assertEqual(r.headers.get("Cache-Control"),"private, no-store")
            self.assertEqual((r.json()["status"],r.json()["value"]),("fresh",0))
            db.execute.return_value=SimpleNamespace(one=lambda:(0,0))
            self.assertEqual(client.get(path,headers=jwt).json(),{"status":"partial","value":None})
        with patch.dict("os.environ", env, clear=True), patch.object(command_center.settings,"test_mode",False), patch.object(command_center,"offset_days",return_value=1):
            db.execute.reset_mock()
            self.assertEqual(client.get(path,headers=jwt).json(),{"status":"partial","value":None})
            db.execute.assert_not_awaited()
