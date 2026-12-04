"""AES-256-GCM envelope encryption with a rotating keyring.

Blob layout (version 1), stored in one `bytea` next to the id of the key that wrapped it:

    0x01 | dek_nonce (12) | wrapped_dek (32 + 16 tag) | data_nonce (12) | ciphertext + tag (16)
"""

import os
from collections.abc import Sequence

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from synitree.platform.config import EncryptionKey
from synitree.shared.sealed import Sealed

VERSION = b"\x01"
NONCE_BYTES = 12
DEK_BYTES = 32
WRAPPED_DEK_BYTES = DEK_BYTES + 16
_HEADER = 1 + NONCE_BYTES + WRAPPED_DEK_BYTES + NONCE_BYTES


class DecryptionError(Exception):
    """Wrong key, wrong context or tampered data. Deliberately says nothing more."""


class Keyring:
    """The first key wraps new data keys; every key can unwrap, which is how rotation works."""

    def __init__(self, keys: Sequence[EncryptionKey]) -> None:
        if not keys:
            raise ValueError("the keyring needs at least one key")
        self._active = keys[0]
        self._by_id = {k.key_id: AESGCM(k.material) for k in keys}

    @property
    def active_id(self) -> str:
        return self._active.key_id

    def seal(self, plaintext: bytes, context: bytes) -> Sealed:
        dek = AESGCM.generate_key(bit_length=256)
        dek_nonce, data_nonce = os.urandom(NONCE_BYTES), os.urandom(NONCE_BYTES)
        wrapped = self._by_id[self._active.key_id].encrypt(dek_nonce, dek, self._wrap_aad())
        ciphertext = AESGCM(dek).encrypt(data_nonce, plaintext, context)
        return Sealed(self._active.key_id, VERSION + dek_nonce + wrapped + data_nonce + ciphertext)

    def open(self, sealed: Sealed, context: bytes) -> bytes:
        kek = self._by_id.get(sealed.key_id)
        blob = sealed.blob
        if kek is None or len(blob) < _HEADER or blob[:1] != VERSION:
            raise DecryptionError("can't decrypt")
        dek_nonce = blob[1 : 1 + NONCE_BYTES]
        wrapped = blob[1 + NONCE_BYTES : 1 + NONCE_BYTES + WRAPPED_DEK_BYTES]
        data_nonce = blob[_HEADER - NONCE_BYTES : _HEADER]
        try:
            dek = kek.decrypt(dek_nonce, wrapped, self._wrap_aad(sealed.key_id))
            return AESGCM(dek).decrypt(data_nonce, blob[_HEADER:], context)
        except InvalidTag as exc:
            raise DecryptionError("can't decrypt") from exc

    def _wrap_aad(self, key_id: str | None = None) -> bytes:
        # Binds a wrapped data key to the key id it claims, so ids can't be swapped on a row.
        return b"synitree/dek/" + (key_id or self._active.key_id).encode()
