from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy import DateTime, create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError

from app.auth import get_current_user
from app.database import get_db
from app.command_center_quickly import campaign_allowlist, dispatch_series, dispatch_statement, utc_window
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
            self.assertEqual(tuple(conn.execute(dispatch_statement((1,), start, end)).one()), (1, 1, 1, 0, 0, 0))
            self.assertEqual(tuple(conn.execute(dispatch_statement((1, 2), start, end)).one()), (2, 2, 2, 0, 0, 0))
            self.assertEqual(tuple(conn.execute(dispatch_statement((3,), start, end)).one()), (0, 0, 0, 0, 0, 0))
            later_start, later_end = utc_window(4, datetime(2026, 12, 18, 12, tzinfo=timezone.utc))
            self.assertEqual(tuple(conn.execute(dispatch_statement((1,), later_start, later_end)).one()), (1, 0, 0, 0, 0, 0))

    def test_exact_internal_edges_and_shared_sql_snapshot(self):
        now = datetime(2026, 10, 25, 1, 13, 35, 123456, tzinfo=timezone.utc)
        start, end = utc_window(4, now)
        six_start, six_end = utc_window(6, now)
        db = create_engine("sqlite://")
        Campaign.__table__.create(db)
        EmailLog.__table__.create(db)
        t = timedelta(hours=1)
        micro = timedelta(microseconds=1)
        stamps = [six_start, six_start+t, start-micro, start, start+t-micro, start+t, start+2*t+micro,
                  end-micro, end, six_start-micro]
        with db.begin() as conn:
            conn.execute(Campaign.__table__.insert(), [{"id":1,"name":"allowed"},{"id":2,"name":"outside"}])
            conn.execute(EmailLog.__table__.insert(), [
                {"campaign_id":1,"lead_id":1,"sent_at":dt,"message_id":"fixture-id"} for dt in stamps
            ] + [{"campaign_id":2,"lead_id":1,"sent_at":start,"message_id":"outside-campaign"},
                 {"campaign_id":1,"lead_id":1,"sent_at":start+t,"message_id":" \t\n "}])
            for a,b,expected in [(start,end,[2,1,1,1]),(six_start,six_end,[1,2,2,1,1,1])]:
                stmt = dispatch_statement((1,),a,b)
                compiled = stmt.compile(dialect=postgresql.dialect())
                sql = str(compiled).lower()
                self.assertEqual(sql.count("from email_log"),1)
                self.assertEqual(sql.count("from campaign"),1)
                self.assertNotIn(" from inbox",sql)
                self.assertIn(a, compiled.params.values())
                self.assertIn(b, compiled.params.values())
                self.assertTrue(all(isinstance(bind.type, DateTime) for bind in compiled.binds.values()
                                    if isinstance(bind.value, datetime)))
                self.assertNotIn("fixture-id",sql)
                covered,total,*bins = conn.execute(stmt).one()
                self.assertEqual((covered,total,bins),(1,sum(expected),expected))
                series = dispatch_series(a,b,total,bins)
                self.assertEqual(series[0]["start"],a.isoformat()+"Z")
                self.assertEqual(series[-1]["end"],b.isoformat()+"Z")
                self.assertEqual([x["value"] for x in series],expected)
                self.assertEqual([x["end"] for x in series[:-1]],[x["start"] for x in series[1:]])

    def test_aggregate_mismatch_rejected(self):
        start,end = utc_window(4,datetime(2026,12,17,tzinfo=timezone.utc))
        for total, counts in ((1,[0]*4),(0,[0]*3),(0,[0,0,0,False]),(0,[-1,1,0,0])):
            with self.assertRaises(ValueError):
                dispatch_series(start,end,total,counts)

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
            self.assertEqual(client.get(path.replace("4","5"),headers=jwt).status_code,422)
            self.assertEqual(client.get(path.replace("4","x"),headers=jwt).status_code,422)
            db.execute.assert_not_awaited()
        env={"COMMAND_CENTER_OWNER_ID":"7","COMMAND_CENTER_QUICKLY_CAMPAIGN_IDS":"1"}
        with patch.dict("os.environ", env, clear=True), patch.object(command_center.settings,"test_mode",False), patch.object(command_center,"offset_days",return_value=0), patch.object(command_center.httpx,"AsyncClient") as provider:
            db.execute.return_value=SimpleNamespace(one=lambda:(1,0,0,0,0,0))
            r=client.get(path,headers=jwt)
            self.assertEqual(r.headers.get("Cache-Control"),"private, no-store")
            data=r.json()
            self.assertEqual((data["status"],data["value"]),("fresh",0))
            series=data["series"]["dispatches"]
            self.assertEqual((series[0]["start"],series[-1]["end"]),(data["start"],data["end"]))
            self.assertEqual([x["value"] for x in series],[0]*4)
            self.assertEqual([set(x) for x in series],[{"start","end","value"}]*4)
            db.execute.assert_awaited_once()
            db.execute.return_value=SimpleNamespace(one=lambda:(0,5,0,0,0,5))
            self.assertEqual(client.get(path,headers=jwt).json(),{"status":"partial","value":None})
            db.execute.return_value=SimpleNamespace(one=lambda:(1,3,0,0,0,2))
            self.assertEqual(client.get(path,headers=jwt).json(),{"status":"error","value":None})
            db.execute.side_effect=SQLAlchemyError("synthetic database failure")
            self.assertEqual(client.get(path,headers=jwt).json(),{"status":"error","value":None})
            provider.assert_not_called()
        with patch.dict("os.environ", env, clear=True), patch.object(command_center.settings,"test_mode",False), patch.object(command_center,"offset_days",return_value=1):
            db.execute.reset_mock()
            self.assertEqual(client.get(path,headers=jwt).json(),{"status":"partial","value":None})
            db.execute.assert_not_awaited()
