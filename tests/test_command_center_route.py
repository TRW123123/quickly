"""Isolated route tests; no Supabase, DB or Quickly production connection."""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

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
        with patch.dict(os.environ, {"COMMAND_CENTER_OWNER_ID": "7"}, clear=True):
            self.assertEqual(self.client.get(self.path).status_code, 401)
            self.assertEqual(self.client.get(self.path, headers={"X-API-Key": "example"}).status_code, 404)
            self.assertEqual(self.client.get(self.path, headers={**self.jwt, "X-Test-User": "8"}).status_code, 404)

    def test_default_deny_and_missing_key_do_not_fetch(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(command_center.httpx, "AsyncClient") as upstream:
            self.assertEqual(self.client.get(self.path, headers=self.jwt).status_code, 404)
            os.environ["COMMAND_CENTER_OWNER_ID"] = "7"
            r = self.client.get(self.path, headers=self.jwt)
            self.assertEqual(r.json(), {"status": "disconnected", "value": None})
            self.assertEqual(r.headers.get("Cache-Control"), "private, no-store")
            upstream.assert_not_called()
