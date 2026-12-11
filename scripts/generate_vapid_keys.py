"""Generate a VAPID key pair for Web Push (run once, keep the private key secret).

    docker compose exec -T app python scripts/generate_vapid_keys.py

Put the three printed lines into the server's .env (never into git):
VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, VAPID_SUBJECT.
"""
import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


key = ec.generate_private_key(ec.SECP256R1())
private_raw = key.private_numbers().private_value.to_bytes(32, "big")
public_raw = key.public_key().public_bytes(
    serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
)
print(f"VAPID_PUBLIC_KEY={_b64(public_raw)}")
print(f"VAPID_PRIVATE_KEY={_b64(private_raw)}")
print("VAPID_SUBJECT=mailto:DEINE-MAIL@BEISPIEL.DE")
