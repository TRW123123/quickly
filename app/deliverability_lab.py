"""Optional adapter for the offline ``mail-deliverability-lab`` engine (cold_b2b).

Opt-in: ``QUICKLY_LAB_PRECHECK=1`` and ``QUICKLY_LAB_DIR`` (folder that contains the
``deliverability_engine`` package).  Runs the lab CLI as a subprocess without a
shell, passes the address on stdin and never sends mail or opens a connection.

Fail-safe: a missing folder, missing Python, timeout, bad output or any other
error yields ``LabResult(available=False)`` and the caller sends as before.
Only the engine's irreversible ``DROP`` decision may skip a lead; QUARANTINE and
WARM_INBOX_ONLY are reported but never block (Quickly does its own DNS check and
this adapter passes no DNS snapshot, so ``dns_unknown`` is expected).
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("quickly.deliverability_lab")

TIMEOUT_SECONDS = 10
BLOCKING_ACTIONS = frozenset({"DROP"})


@dataclass
class LabResult:
    available: bool
    action: str = ""
    reasons: list[str] = field(default_factory=list)

    @property
    def blocks(self) -> bool:
        return self.available and self.action in BLOCKING_ACTIONS


def lab_enabled() -> bool:
    return os.getenv("QUICKLY_LAB_PRECHECK", "0").strip().lower() in ("1", "true", "yes", "on")


def _lab_dir() -> Path | None:
    raw = os.getenv("QUICKLY_LAB_DIR", "").strip()
    if not raw:
        return None
    path = Path(raw)
    return path if (path / "deliverability_engine" / "__init__.py").is_file() else None


def check_recipient(email: str, lead_id: str = "1") -> LabResult:
    """Run ``check-list --mode cold-b2b`` for one address.  Never raises."""
    try:
        lab = _lab_dir()
        if lab is None or not email:
            return LabResult(False)
        row = json.dumps({"email": email, "lead_id": str(lead_id)})
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [sys.executable, "-m", "deliverability_engine", "check-list", "-",
             "--format", "jsonl", "--mode", "cold-b2b"],
            input=row, capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
            cwd=str(lab), env={**os.environ, "PYTHONPATH": str(lab)}, check=False,
        )
        if proc.returncode != 0:
            log.warning("lab CLI exit %s (ignored)", proc.returncode)
            return LabResult(False)
        first = json.loads(proc.stdout)["results"][0]
        return LabResult(True, str(first.get("action", "")), [str(r) for r in first.get("reasons", [])])
    except Exception as exc:  # noqa: BLE001 - fail-safe by design
        log.warning("lab pre-check unavailable (%s), sending as before", type(exc).__name__)
        return LabResult(False)
