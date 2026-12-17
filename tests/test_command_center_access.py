from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import create_access_token, create_refresh_token
from app.database import get_db
from app.routers import command_center


class OwnerCapabilityTest(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(command_center.router)
        self.lookups = []
        rows = {7: SimpleNamespace(id=7, role="admin", is_active=True),
                8: SimpleNamespace(id=8, role="admin", is_active=True),
                9: SimpleNamespace(id=9, role="admin", is_active=False)}

        async def get(_model, user_id):
            self.lookups.append(user_id)
            return rows.get(user_id)

        app.dependency_overrides[get_db] = lambda: SimpleNamespace(get=get)
        self.client = TestClient(app, base_url="https://fixture.invalid")
        self.path = "/api/command-center/access"

    def call(self, token=None, key=None, cookie=None):
        headers = {}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if key is not None:
            headers["X-API-Key"] = key
        if cookie is not None:
            headers["Cookie"] = "access_token=" + cookie
        response = self.client.get(self.path, headers=headers)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        return response

    def test_owner_only_no_upstream(self):
        with patch.dict("os.environ", {"COMMAND_CENTER_OWNER_ID": "7"}), patch.object(command_center.httpx, "AsyncClient") as upstream:
            self.assertEqual(self.call(create_access_token(7, "admin")).json(), {"allowed": True})
            self.assertEqual(self.call(create_access_token(8, "admin")).status_code, 404)
            self.assertEqual(self.call(create_access_token(9, "admin")).status_code, 401)
            self.assertEqual(self.call(create_access_token(10, "admin")).status_code, 401)
            self.assertEqual(self.lookups, [7, 8, 9, 10])
            upstream.assert_not_called()

    def test_fails_closed_when_owner_unconfigured(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(self.call(create_access_token(7, "admin")).status_code, 404)

    def test_ignores_cookie_and_api_keys_and_rejects_nonaccess_or_invalid_jwt(self):
        with patch.dict("os.environ", {"COMMAND_CENTER_OWNER_ID": "7"}):
            self.assertEqual(self.call().status_code, 401)
            self.assertEqual(self.call(cookie=create_access_token(7, "admin")).status_code, 401)
            self.assertEqual(self.call(key="fixture-key").status_code, 404)
            self.assertEqual(self.call(token=create_access_token(7, "admin"), key="fixture-key").status_code, 404)
            self.assertEqual(self.call(token="fixture-key").status_code, 401)
            self.assertEqual(self.call(token=create_refresh_token(7, "admin")).status_code, 401)
            self.assertEqual(self.call(token="forged.jwt.value").status_code, 401)
            self.assertEqual(self.lookups, [])


if __name__ == "__main__":
    unittest.main()
