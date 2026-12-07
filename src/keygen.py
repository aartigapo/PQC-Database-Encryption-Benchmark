"""Make the long-term key pairs once and save them in keys/ (never committed).

    python src/keygen.py

Every worker process loads the same keys, so all modes and all runs use identical keys.
"""
import oqs
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from config import KEM_ALG, KEY_DIR, RSA_BITS


def main():
    KEY_DIR.mkdir(parents=True, exist_ok=True)

    # RSA-2048 key pair (classical and hybrid modes)
    rsa_private = rsa.generate_private_key(public_exponent=65537, key_size=RSA_BITS)
    (KEY_DIR / "rsa_private.pem").write_bytes(rsa_private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),   # fine for fake/benchmark keys; never do this in production
    ))

    # ML-KEM-768 key pair (pqc and hybrid modes)
    with oqs.KeyEncapsulation(KEM_ALG) as kem:
        public_key = kem.generate_keypair()
        secret_key = kem.export_secret_key()
    (KEY_DIR / "mlkem_public.bin").write_bytes(public_key)
    (KEY_DIR / "mlkem_secret.bin").write_bytes(secret_key)

    print(f"Saved keys to {KEY_DIR}")
    print(f"  RSA-{RSA_BITS} private key (PEM)")
    print(f"  {KEM_ALG} public key {len(public_key)} B, secret key {len(secret_key)} B")


if __name__ == "__main__":
    main()
