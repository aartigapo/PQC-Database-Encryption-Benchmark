"""Envelope encryption of one record, in four modes.

Every encrypting mode does the same steps, so only the key protection differs:
  1. make secret material   (classical: random secret wrapped with RSA-OAEP,
                             pqc: ML-KEM encapsulation, hybrid: both)
  2. derive the AES-256 key with HKDF-SHA-256
  3. encrypt the record with AES-256-GCM and a fresh random 12-byte nonce
Stored per record: key_material, nonce, ciphertext. The AES key itself is never stored.

"plain" stores the record unencrypted. It is a reference line, not a security mode.
"""
import os

import oqs
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from config import KEM_ALG, KEY_DIR, RSA_BITS

OAEP = padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)
RSA_WRAPPED_LEN = RSA_BITS // 8   # 256 bytes for RSA-2048


def derive_key(secret: bytes, info: bytes) -> bytes:
    """HKDF-SHA-256: turn raw secret material into a 32-byte AES-256 key."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(secret)


def aes_encrypt(key: bytes, plaintext: bytes):
    nonce = os.urandom(12)
    return nonce, AESGCM(key).encrypt(nonce, plaintext, None)


def aes_decrypt(key: bytes, nonce: bytes, ciphertext: bytes) -> bytes:
    # Raises cryptography.exceptions.InvalidTag if anything was changed
    return AESGCM(key).decrypt(nonce, ciphertext, None)


def load_keys():
    rsa_private = serialization.load_pem_private_key(
        (KEY_DIR / "rsa_private.pem").read_bytes(), password=None)
    return {
        "rsa_private": rsa_private,
        "rsa_public": rsa_private.public_key(),
        "kem_public": (KEY_DIR / "mlkem_public.bin").read_bytes(),
        "kem_secret": (KEY_DIR / "mlkem_secret.bin").read_bytes(),
    }


class PlainMode:
    name = "plain"

    def __init__(self, keys=None):
        pass

    def encrypt(self, plaintext: bytes):
        return b"", b"", plaintext

    def decrypt(self, key_material, nonce, ciphertext) -> bytes:
        return bytes(ciphertext)


class ClassicalMode:
    """RSA-2048-OAEP (SHA-256) wraps a fresh 32-byte secret per record."""
    name = "classical"
    INFO = b"pqc-bench/classical/v1"

    def __init__(self, keys):
        self.rsa_public = keys["rsa_public"]
        self.rsa_private = keys["rsa_private"]

    def encrypt(self, plaintext: bytes):
        secret = os.urandom(32)
        wrapped = self.rsa_public.encrypt(secret, OAEP)
        nonce, ct = aes_encrypt(derive_key(secret, self.INFO), plaintext)
        return wrapped, nonce, ct

    def decrypt(self, key_material, nonce, ciphertext) -> bytes:
        secret = self.rsa_private.decrypt(bytes(key_material), OAEP)
        return aes_decrypt(derive_key(secret, self.INFO), bytes(nonce), bytes(ciphertext))


class PQCMode:
    """ML-KEM-768 encapsulation per record."""
    name = "pqc"
    INFO = b"pqc-bench/pqc/v1"

    def __init__(self, keys):
        self.kem_public = keys["kem_public"]
        # One liboqs object for encapsulating, one holding the secret key for decapsulating.
        # Reused for the whole process (safe: each process runs one thread).
        self._encap = oqs.KeyEncapsulation(KEM_ALG)
        self._decap = oqs.KeyEncapsulation(KEM_ALG, keys["kem_secret"])

    def encrypt(self, plaintext: bytes):
        kem_ct, shared = self._encap.encap_secret(self.kem_public)
        nonce, ct = aes_encrypt(derive_key(shared, self.INFO), plaintext)
        return kem_ct, nonce, ct

    def decrypt(self, key_material, nonce, ciphertext) -> bytes:
        shared = self._decap.decap_secret(bytes(key_material))
        return aes_decrypt(derive_key(shared, self.INFO), bytes(nonce), bytes(ciphertext))


class HybridMode:
    """Both: key_material = RSA-wrapped secret (256 B) || ML-KEM ciphertext (1,088 B).
    The AES key is HKDF over both secrets, so an attacker must break RSA AND ML-KEM."""
    name = "hybrid"
    INFO = b"pqc-bench/hybrid/v1"

    def __init__(self, keys):
        self.rsa_public = keys["rsa_public"]
        self.rsa_private = keys["rsa_private"]
        self.kem_public = keys["kem_public"]
        self._encap = oqs.KeyEncapsulation(KEM_ALG)
        self._decap = oqs.KeyEncapsulation(KEM_ALG, keys["kem_secret"])

    def encrypt(self, plaintext: bytes):
        rsa_secret = os.urandom(32)
        wrapped = self.rsa_public.encrypt(rsa_secret, OAEP)
        kem_ct, kem_secret = self._encap.encap_secret(self.kem_public)
        nonce, ct = aes_encrypt(derive_key(rsa_secret + kem_secret, self.INFO), plaintext)
        return wrapped + kem_ct, nonce, ct

    def decrypt(self, key_material, nonce, ciphertext) -> bytes:
        km = bytes(key_material)
        rsa_secret = self.rsa_private.decrypt(km[:RSA_WRAPPED_LEN], OAEP)
        kem_secret = self._decap.decap_secret(km[RSA_WRAPPED_LEN:])
        key = derive_key(rsa_secret + kem_secret, self.INFO)
        return aes_decrypt(key, bytes(nonce), bytes(ciphertext))


MODE_CLASSES = {m.name: m for m in (PlainMode, ClassicalMode, PQCMode, HybridMode)}


def make_mode(name: str, keys=None):
    cls = MODE_CLASSES[name]
    if cls is not PlainMode and keys is None:
        keys = load_keys()
    return cls(keys)
