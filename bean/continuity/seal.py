"""Authenticated encryption and key handling for the continuity store.

stdlib-only by design, matching BEAN Core's zero-dependency rule:

* Key derivation: ``hashlib.scrypt`` from the owner passphrase.
* Cipher: HMAC-SHA256 in counter mode as a keystream (a PRF-CTR
  construction), then encrypt-then-MAC with an independent HMAC-SHA256 key.
* Every record gets its own random 32-byte key, wrapped by the master key.
  Destroying the wrapped key makes that record's ciphertext unrecoverable
  (crypto-shredding), which is how real deletion coexists with an
  append-only audit trail.

Honest limits: this is a standard construction built from a standard PRF, not
an independently audited library. Envelopes are versioned (``SEAL_VERSION``)
so stores can migrate to AES-GCM / XChaCha20-Poly1305 without format guessing.
Keys live in process memory while the store is unlocked.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import struct

SEAL_VERSION = 1
_NONCE = 16
_TAG = 32
DEFAULT_KDF = {"n": 2 ** 15, "r": 8, "p": 1}


class SealError(Exception):
    """Raised when an envelope is malformed, tampered with, or the key is wrong."""


def derive_master_key(passphrase: str, salt: bytes, *, n: int, r: int, p: int) -> bytes:
    if not isinstance(passphrase, str) or len(passphrase) < 8:
        raise ValueError("passphrase must be at least 8 characters")
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                          maxmem=128 * r * (n + p + 2) + 1024 * 1024, dklen=32)


def _subkey(key: bytes, label: bytes) -> bytes:
    return hmac.new(key, b"bean-seal/1 " + label, hashlib.sha256).digest()


def _keystream_xor(key: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    for block, offset in enumerate(range(0, len(data), 32)):
        pad = hmac.new(key, nonce + struct.pack(">Q", block), hashlib.sha256).digest()
        chunk = data[offset:offset + 32]
        out[offset:offset + len(chunk)] = bytes(a ^ b for a, b in zip(chunk, pad))
    return bytes(out)


def seal(key: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    if len(key) != 32:
        raise ValueError("key must be 32 bytes")
    nonce = os.urandom(_NONCE)
    ct = _keystream_xor(_subkey(key, b"enc"), nonce, plaintext)
    header = bytes([SEAL_VERSION]) + nonce
    tag = hmac.new(_subkey(key, b"mac"), header + struct.pack(">I", len(aad)) + aad + ct,
                   hashlib.sha256).digest()
    return header + ct + tag


def open_sealed(key: bytes, envelope: bytes, aad: bytes = b"") -> bytes:
    if not isinstance(envelope, (bytes, bytearray)) or len(envelope) < 1 + _NONCE + _TAG:
        raise SealError("malformed envelope")
    if envelope[0] != SEAL_VERSION:
        raise SealError(f"unsupported seal version {envelope[0]}")
    header, ct, tag = envelope[:1 + _NONCE], envelope[1 + _NONCE:-_TAG], envelope[-_TAG:]
    expected = hmac.new(_subkey(key, b"mac"), header + struct.pack(">I", len(aad)) + aad + ct,
                        hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise SealError("authentication failed (tampered data or wrong key)")
    return _keystream_xor(_subkey(key, b"enc"), header[1:], ct)


def blind(key: bytes, label: str, value: str) -> str:
    """Keyed, non-reversible identifier used for search and dedup indexes."""
    return hmac.new(_subkey(key, b"idx"), f"{label}\x1f{value}".encode("utf-8"),
                    hashlib.sha256).hexdigest()
