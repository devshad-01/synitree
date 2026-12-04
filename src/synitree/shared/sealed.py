"""Ciphertext with the id of the key that can open it. Produced and opened by the keyring."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Sealed:
    key_id: str
    blob: bytes = field(repr=False)
