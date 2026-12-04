import os

import pytest

from synitree.platform.config import EncryptionKey
from synitree.platform.crypto.envelope import DecryptionError, Keyring
from synitree.shared.sealed import Sealed

OLD = EncryptionKey("old", os.urandom(32))
NEW = EncryptionKey("new", os.urandom(32))
CONTEXT = b"tenant-a/connection-1"


def test_round_trip() -> None:
    ring = Keyring([NEW])
    sealed = ring.seal(b'{"token":"s3cret"}', CONTEXT)
    assert sealed.key_id == "new"
    assert b"s3cret" not in sealed.blob
    assert ring.open(sealed, CONTEXT) == b'{"token":"s3cret"}'


def test_same_plaintext_never_produces_the_same_blob() -> None:
    ring = Keyring([NEW])
    assert ring.seal(b"x", CONTEXT).blob != ring.seal(b"x", CONTEXT).blob


def test_a_blob_moved_to_another_row_does_not_decrypt() -> None:
    ring = Keyring([NEW])
    sealed = ring.seal(b"secret", CONTEXT)
    with pytest.raises(DecryptionError):
        ring.open(sealed, b"tenant-b/connection-1")


def test_rotation_keeps_old_blobs_readable() -> None:
    before = Keyring([OLD]).seal(b"secret", CONTEXT)
    rotated = Keyring([NEW, OLD])
    assert rotated.active_id == "new"
    assert rotated.open(before, CONTEXT) == b"secret"
    assert rotated.seal(b"secret", CONTEXT).key_id == "new"


def test_retired_key_means_unreadable() -> None:
    before = Keyring([OLD]).seal(b"secret", CONTEXT)
    with pytest.raises(DecryptionError):
        Keyring([NEW]).open(before, CONTEXT)


def test_key_id_on_the_row_is_authenticated() -> None:
    twin = EncryptionKey("twin", OLD.material)
    sealed = Keyring([OLD]).seal(b"secret", CONTEXT)
    with pytest.raises(DecryptionError):
        Keyring([OLD, twin]).open(Sealed("twin", sealed.blob), CONTEXT)


@pytest.mark.parametrize("mutate", [lambda b: b[:-1], lambda b: b"\x02" + b[1:], lambda b: b[:20]])
def test_tampered_or_truncated_blobs_fail(mutate: object) -> None:
    ring = Keyring([NEW])
    sealed = ring.seal(b"secret", CONTEXT)
    assert callable(mutate)
    with pytest.raises(DecryptionError):
        ring.open(Sealed(sealed.key_id, mutate(sealed.blob)), CONTEXT)


def test_flipped_ciphertext_bit_fails() -> None:
    ring = Keyring([NEW])
    sealed = ring.seal(b"secret", CONTEXT)
    blob = bytearray(sealed.blob)
    blob[-1] ^= 1
    with pytest.raises(DecryptionError):
        ring.open(Sealed(sealed.key_id, bytes(blob)), CONTEXT)


def test_sealed_repr_hides_the_blob() -> None:
    sealed = Keyring([NEW]).seal(b"secret", CONTEXT)
    assert sealed.blob.hex() not in repr(sealed)


def test_an_empty_keyring_is_refused() -> None:
    with pytest.raises(ValueError, match="at least one key"):
        Keyring([])
