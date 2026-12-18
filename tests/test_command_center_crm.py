from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.command_center_crm import crm_summary_endpoint, parse_crm_snapshot
from app.routers import command_center


class CrmSnapshotTest(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(command_center.router)
        def identity(req: Request):
            if not (req.headers.get("authorization") or req.headers.get("x-api-key")):
                raise HTTPException(401)
            return SimpleNamespace(id=int(req.headers.get("x-test-user", "7")))
        app.dependency_overrides[get_current_user] = identity
        self.client = TestClient(app)
        self.path = "/api/command-center/crm/snapshot"
        self.jwt = {"Authorization": "Bearer a.b.c"}

    def test_strict_scope_preserves_covered_zero_and_drops_other_fields(self):
        actual = parse_crm_snapshot([{"open_count": 0, "won_count": 7, "name": "not exported"}],
                                    datetime(2026, 12, 17, 8, tzinfo=timezone.utc))
        self.assertEqual(actual, {"status": "fresh", "scope": "snapshot",
                                  "metrics": {"open_count":0,"won_count":7},
                                  "read_at":"2026-12-17T08:00:00+00:00"})
        for rows in ([], [{"open_count":True,"won_count":1}], [{"open_count":-1,"won_count":1}], [{},{}]):
            with self.assertRaises((ValueError, KeyError)):
                parse_crm_snapshot(rows)
        with self.assertRaises(ValueError):
            crm_summary_endpoint("https://abcdefghijklmnopqrst.supabase.co.evil.example")

    def test_denies_anon_key_wrong_owner_and_no_scope(self):
        with patch.dict("os.environ", {}, clear=True), patch.object(command_center.httpx, "AsyncClient") as upstream:
            self.assertEqual(self.client.get(self.path).status_code,401)
            self.assertEqual(self.client.get(self.path,headers=self.jwt).status_code,404)
            with patch.dict("os.environ", {"COMMAND_CENTER_OWNER_ID":"7"}):
                self.assertEqual(self.client.get(self.path,headers={"X-API-Key":"test"}).status_code,404)
                self.assertEqual(self.client.get(self.path,headers={**self.jwt,"X-Test-User":"8"}).status_code,404)
                r = self.client.get(self.path,headers=self.jwt)
                self.assertEqual(r.json(), {"status":"disconnected","scope":"snapshot","metrics":None})
                self.assertEqual(r.headers["Cache-Control"], "private, no-store")
            upstream.assert_not_called()

    def test_aggregate_only_rpc_and_upstream_failure(self):
        url = "https://abcdefghijklmnopqrst.supabase.co"
        env = {"COMMAND_CENTER_OWNER_ID":"7","COMMAND_CENTER_CRM_SUPABASE_URL":url,
               "COMMAND_CENTER_CRM_PUBLISHABLE_KEY":"sb_publishable_Fixture"}
        with patch.dict("os.environ", env, clear=True), patch.object(command_center.httpx,"AsyncClient") as cls:
            upstream=AsyncMock()
            cls.return_value.__aenter__.return_value=upstream
            response=MagicMock(status_code=200)
            response.json.return_value=[{"open_count":0,"won_count":2}]
            upstream.post.return_value=response
            r=self.client.get(self.path,headers=self.jwt)
            self.assertEqual(r.json()["metrics"],{"open_count":0,"won_count":2})
            cls.assert_called_once_with(timeout=5.0, follow_redirects=False)
            upstream.post.assert_awaited_once_with(url+"/rest/v1/rpc/profilfoto_lab_get_deal_summary",
                                                   headers={"apikey":"sb_publishable_Fixture"},json={})
            response.status_code=206
            self.assertEqual(self.client.get(self.path,headers=self.jwt).json(),
                             {"status":"error","scope":"snapshot","metrics":None})
            upstream.post.side_effect=httpx.ConnectError("unavailable")
            self.assertEqual(self.client.get(self.path,headers=self.jwt).json(),
                             {"status":"error","scope":"snapshot","metrics":None})
