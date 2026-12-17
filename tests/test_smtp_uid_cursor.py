"""Mock IMAP regressions for the current unibox function and replay guard.

Extract only the relevant functions so these tests need neither app startup
nor an IMAP host, database driver, connector, credentials or message content.
"""
import ast
import logging
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "app" / "unibox.py"


def load_fn(name, **bindings):
    source = ast.parse(SOURCE.read_text())
    body = next(n for n in source.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)
    unit = ast.Module(body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0),
                            body],
                      type_ignores=[])
    scope = dict(_SMTP_SYNC_FETCH_CAP=999, log=logging.getLogger(__name__), **bindings)
    exec(compile(ast.fix_missing_locations(unit), str(SOURCE), "exec"), scope)
    return scope[name]


class FakeMailbox:
    def __init__(self, uids, *, gone=(), failures=(), throws=(), status=(29,), probe_error=False):
        self.uids = uids
        self.gone = set(gone)
        self.failures = set(failures)
        self.throws = set(throws)
        self.statuses = iter(status)
        self.last_status = None
        self.probe_error = probe_error
        self.fetched = []
        self.probed = []
        self.logged_out = False

    def status(self, name, fields):
        assert name == "INBOX"
        self.last_status = next(self.statuses, self.last_status)
        return ("OK", [f"INBOX (UIDVALIDITY {self.last_status} UIDNEXT 999)".encode()]) if self.last_status is not None else ("NO", [])

    def uid(self, command, *args):
        if command == "search":
            criteria = args[-1]
            return self.search(criteria)
        uid = int(args[0])
        assert command == "fetch" and args[-1] == "(RFC822)"
        self.fetched.append(uid)
        if uid in self.throws:
            raise OSError("fixture: temporary IMAP error")
        if uid in self.gone or uid in self.failures:
            return "OK", [None]
        return "OK", [(b"fixture", b"fixture")]

    def search(self, criteria):
        rhs = criteria.split(":")[1]
        if rhs == "*":
            # IMAP wildcard may also return the highest already-known UID.
            return "OK", [(" ".join(map(str, self.uids))).encode()]
        uid = int(rhs)
        assert criteria == "UID " + rhs + ":" + rhs
        self.probed.append(uid)
        if self.probe_error:
            return "NO", [None]
        return "OK", [b"" if uid in self.gone else str(uid).encode()]

    def logout(self):
        self.logged_out = True


class CursorContinuityTest(unittest.TestCase):
    def fetch(self, mailbox, checkpoint=0, cap=999, validity=29):
        fake = types.ModuleType("app.smtp_utils")
        fake._imap_connect = lambda account, timeout: mailbox
        fake.smtp_timeout_seconds = lambda default: default
        with patch.dict(sys.modules, {"app.smtp_utils": fake}):
            v, rows = load_fn("_fetch_smtp_new_messages")(None, validity, checkpoint, cap)
        self.assertTrue(mailbox.logged_out)
        return v, [uid for uid, _ in rows]

    def test_batch_cap_carries_oldest_prefix_over_multiple_polls(self):
        mailbox = FakeMailbox([5, 2, 1, 3, 5, 4])
        _, first = self.fetch(mailbox, cap=3)
        _, second = self.fetch(mailbox, checkpoint=max(first), cap=3)
        _, done = self.fetch(mailbox, checkpoint=max(second), cap=3)
        self.assertEqual((first, second, done), ([1, 2, 3], [4, 5], []))
        self.assertEqual(mailbox.fetched, [1, 2, 3, 4, 5])

    def test_transient_fetch_failure_never_commits_past_failed_uid(self):
        for fault in ("failures", "throws"):
            with self.subTest(fault=fault):
                mailbox = FakeMailbox([6, 7, 8], **{fault: [7]})
                _, first = self.fetch(mailbox, checkpoint=5)
                self.assertEqual(first, [6])
                self.assertEqual(mailbox.fetched, [6, 7])
                self.assertEqual(mailbox.probed, [7])
                getattr(mailbox, fault).clear()
                _, retry = self.fetch(mailbox, checkpoint=max(first))
                self.assertEqual(retry, [7, 8])
                self.assertEqual(mailbox.fetched, [6, 7, 7, 8])

    def test_natural_sparse_uids_and_inclusive_wildcard(self):
        mailbox = FakeMailbox([5, 8, 24])
        self.assertEqual(self.fetch(mailbox, checkpoint=5), (29, [8, 24]))
        self.assertEqual(mailbox.probed, [])

    def test_expunged_uid_can_be_passed_only_with_same_validity(self):
        mailbox = FakeMailbox([6, 7, 8], gone=[7], status=[29, 29])
        self.assertEqual(self.fetch(mailbox, checkpoint=5), (29, [6, 8]))
        self.assertEqual(mailbox.probed, [7])
        self.assertEqual(mailbox.fetched, [6, 7, 8])

    def test_uncertain_presence_or_uidvalidity_parks_checkpoint(self):
        cases = (
            FakeMailbox([6, 7, 8], gone=[7], status=[29, 30]),
            FakeMailbox([6, 7, 8], gone=[7], status=[None]),
            FakeMailbox([6, 7, 8], gone=[7], probe_error=True),
        )
        for box in cases:
            self.assertEqual(self.fetch(box, checkpoint=5), (29, [6]))
            self.assertEqual(box.fetched, [6, 7])

    def test_mailbox_reconfigured_and_other_mailbox_are_independent(self):
        recreated = FakeMailbox([2, 3], status=[30])
        separate = FakeMailbox([2, 3], status=[29])
        self.assertEqual(self.fetch(recreated, checkpoint=8), (30, [2, 3]))
        self.assertEqual(self.fetch(separate, checkpoint=8), (29, []))


class ExistingReplayGuardTest(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_provider_or_rfc_identity_returns_before_side_effects(self):
        class Message:
            inbox_id, message_id, rfc_message_id = 1, "old-provider-id", "<fixture>"
        class Statement:
            def where(self, *args): return self
            def limit(self, _n): return self
        class Database:
            def __init__(self, hits): self.hits, self.lookups = iter(hits), 0
            async def execute(self, _stmt):
                self.lookups += 1
                return types.SimpleNamespace(scalar_one_or_none=lambda: next(self.hits))
            def add(self, _row): raise AssertionError("replay attempted write")
            async def flush(self): raise AssertionError("replay attempted flush")
        async def never(*args, **kwargs):
            raise AssertionError("replay attempted thread write / processing")
        proc = load_fn("_process_smtp_inbound_message", select=lambda _: Statement(),
                       SmtpMessage=Message, _upsert_smtp_thread=never)
        existing = Message()
        for hits, expected_lookups in (([existing], 1), ([None, existing], 2)):
            db = Database(hits)
            result = await proc(db, inbox=types.SimpleNamespace(id=1), parsed={"message_id": "<fixture>"},
                                message_pk="previous-or-new-provider-id", thread_key="<fixture>")
            self.assertEqual(result, (existing, False, None))
            self.assertEqual(db.lookups, expected_lookups)


if __name__ == "__main__":
    unittest.main()
