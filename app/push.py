"""Web push: encrypts a message for one browser (RFC 8291) and signs the request (VAPID, RFC 8292).

The push service of the browser vendor only transports bytes it cannot read.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import struct
import time
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.models import AppKey

log = logging.getLogger("tellerblick")

KEY_NAME = "vapid"
MAX_AGE = 4 * 3600  # a reminder from the morning is worthless in the evening
# The address comes from the browser: without this list the server could be told to call anything in the network.
SERVICES = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    ".push.apple.com",
    ".notify.windows.com",
)

__all__ = ["InvalidTag", "Push", "allowed", "decode", "encode", "encrypt", "private_key", "public_text"]


def encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def allowed(endpoint: str) -> bool:
    try:
        parts = urlsplit(endpoint)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return False
    known = any(host.endswith(s) if s.startswith(".") else host == s for s in SERVICES)
    return parts.scheme == "https" and port in (None, 443) and "@" not in parts.netloc and known


def _point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def read_point(data: bytes) -> ec.EllipticCurvePublicKey:
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), data)


def private_key(session: Session) -> ec.EllipticCurvePrivateKey:
    """Created on first use and kept in the database, so all instances sign with the same key."""
    stored = session.get(AppKey, KEY_NAME)
    if stored is None:
        fresh = ec.generate_private_key(ec.SECP256R1())
        secret = fresh.private_bytes(
            serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        session.add(AppKey(name=KEY_NAME, value=encode(secret)))
        try:
            session.commit()
        except IntegrityError:  # the other instance was faster
            session.rollback()
        stored = session.get_one(AppKey, KEY_NAME)
    key = serialization.load_der_private_key(decode(stored.value), None)
    assert isinstance(key, ec.EllipticCurvePrivateKey)  # noqa: S101
    return key


def public_text(key: ec.EllipticCurvePrivateKey) -> str:
    return encode(_point(key.public_key()))


def _derive(secret: bytes, salt: bytes, info: bytes, length: int) -> bytes:
    return HKDF(hashes.SHA256(), length, salt, info).derive(secret)


def encrypt(
    message: bytes,
    p256dh: bytes,
    auth: bytes,
    sender: ec.EllipticCurvePrivateKey | None = None,
    salt: bytes | None = None,
) -> bytes:
    """One record with the content coding aes128gcm. `sender` and `salt` are only given by the tests."""
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    own = _point(sender.public_key())
    shared = sender.exchange(ec.ECDH(), read_point(p256dh))
    secret = _derive(shared, auth, b"WebPush: info\0" + p256dh + own, 32)
    key = _derive(secret, salt, b"Content-Encoding: aes128gcm\0", 16)
    nonce = _derive(secret, salt, b"Content-Encoding: nonce\0", 12)
    body = AESGCM(key).encrypt(nonce, message + b"\x02", None)
    return salt + struct.pack("!IB", 4096, len(own)) + own + body


def authorization(key: ec.EllipticCurvePrivateKey, endpoint: str, contact: str) -> str:
    parts = urlsplit(endpoint)
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": contact}
    head = {"typ": "JWT", "alg": "ES256"}
    signed = ".".join(encode(json.dumps(part, separators=(",", ":")).encode()) for part in (head, claims))
    r, s = decode_dss_signature(key.sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
    token = f"{signed}.{encode(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    return f"vapid t={token}, k={public_text(key)}"


class Push:
    def __init__(self, contact: str, client: httpx.AsyncClient | None = None) -> None:
        self.contact = contact
        self.client = client or httpx.AsyncClient(timeout=15)

    async def close(self) -> None:
        await self.client.aclose()

    async def send(
        self, key: ec.EllipticCurvePrivateKey, endpoint: str, p256dh: str, auth: str, message: dict[str, str]
    ) -> bool:
        """False: the browser does not want messages any more, the device can be forgotten."""
        body = encrypt(json.dumps(message, ensure_ascii=False).encode(), decode(p256dh), decode(auth))
        headers = {
            "Authorization": authorization(key, endpoint, self.contact),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(MAX_AGE),
            "Urgency": "normal",
        }
        try:
            response = await self.client.post(endpoint, content=body, headers=headers)
        except httpx.HTTPError as exc:
            log.warning("push service not reachable: %s", type(exc).__name__)
            return True
        if response.status_code in (404, 410):
            return False
        if response.status_code >= 400:
            log.warning("push service answers HTTP %s", response.status_code)
        return True
