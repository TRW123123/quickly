"""Isolated route tests; no Supabase, DB or Quickly production connection."""
import os
from datetime import datetime, timezone

import httpx
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.routers import command_center


class CommandCenterRouteTest(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(command_center.router)
        def identity(request: Request):
            if not request.headers.get("authorization") and not request.headers.get("x-api-key"):
                raise HTTPException(401)
            return SimpleNamespace(id=int(request.headers.get("x-test-user", "7")))
        app.dependency_overrides[get_current_user] = identity
        self.client = TestClient(app)
        self.path = "/api/command-center/profilfoto/daily"
        self.jwt = {"Authorization": "Bearer a.b.c"}

    def test_denies_anon_api_key_and_wrong_owner(self):
        with patch.dict(os.environ, {"COMMAND_CENTER_OWNER_ID": "7"}, clear=True), patch.object(command_center.httpx, "AsyncClient") as upstream:
            self.assertEqual(self.client.get(self.path).status_code, 401)
            self.assertEqual(self.client.get(self.path, headers={"X-API-Key": "example"}).status_code, 404)
            self.assertEqual(self.client.get(self.path, headers={**self.jwt, "X-Test-User": "8"}).status_code, 404)
            upstream.assert_not_called()

    def test_default_deny_and_missing_key_do_not_fetch(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(command_center.httpx, "AsyncClient") as upstream:
            self.assertEqual(self.client.get(self.path, headers=self.jwt).status_code, 404)
            os.environ["COMMAND_CENTER_OWNER_ID"] = "7"
            r = self.client.get(self.path, headers=self.jwt)
            self.assertEqual(r.json(), {"status": "disconnected", "value": None})
            self.assertEqual(r.headers.get("Cache-Control"), "private, no-store")
            upstream.assert_not_called()


    def test_only_complete_valid_upstream_data_adds_private_series(self):
        url = "https://abcdefghijklmnopqrst.supabase.co"
        endpoint = url + "/rest/v1/rpc/lab_clicks_daily"
        env = {"COMMAND_CENTER_OWNER_ID": "7", "COMMAND_CENTER_LAB_SUPABASE_URL": url,
               "COMMAND_CENTER_LAB_PUBLISHABLE_KEY": "sb_publishable_Fixture"}
        data = [{"day":"2026-12-12","is_utm":False,"clicks":2,
                 "source":"DO_NOT_EXPOSE","medium":"DO_NOT_EXPOSE","campaign":"DO_NOT_EXPOSE"}]
        def response(values, content_range):
            headers = {"Content-Range":content_range} if content_range else {}
            return httpx.Response(200, headers=headers, json=values, request=httpx.Request("POST",endpoint))

        with patch.dict(os.environ, env, clear=True), patch.object(command_center.httpx, "AsyncClient") as cls, patch.object(command_center, "datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026,12,16,23,59,tzinfo=timezone.utc)
            upstream = AsyncMock()
            cls.return_value.__aenter__.return_value = upstream
            upstream.post.return_value = response(data, "0-0/1")
            r = self.client.get(self.path, headers=self.jwt)
            self.assertEqual(r.headers.get("Cache-Control"), "private, no-store")
            self.assertEqual(r.json()["series"], {"utm_closed_days":[
                {"date":f"2026-12-{day}", "value":0 if day==12 else None} for day in range(10,17)
            ]})
            self.assertNotIn("DO_NOT_EXPOSE", r.text)
            upstream.post.assert_awaited_once_with(endpoint,
                headers={"apikey":"sb_publishable_Fixture", "Prefer":"count=exact"},
                params={"limit":1001}, json={"p_days":9})
            cls.assert_called_once_with(timeout=5.0, follow_redirects=False)
            for bad_data, bad_range in ((data, None), (data, "0-0/2"), ([{"day":"broken"}], "0-0/1"), (data+data, "0-1/2")):
                upstream.post.return_value = response(bad_data,bad_range)
                r = self.client.get(self.path, headers=self.jwt)
                self.assertEqual(r.headers.get("Cache-Control"), "private, no-store")
                self.assertEqual(r.json(), {"status":"error","value":None})
            upstream.post.return_value = response([], "*/0")
            r = self.client.get(self.path, headers=self.jwt)
            self.assertEqual(r.json()["status"],"partial")
            self.assertIsNone(r.json()["value"])
            self.assertTrue(all(x["value"] is None for x in r.json()["series"]["utm_closed_days"]))
