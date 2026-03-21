import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import config


def _key_bytes():
    key_hex = config.ENCRYPTION_KEY
    try:
        return bytes.fromhex(key_hex)
    except ValueError:
        return (key_hex.encode("utf-8") + b"0" * 32)[:32]


def encrypt_bytes(data_bytes):
    key = _key_bytes()
    iv = os.urandom(12)
    aesgcm = AESGCM(key)
    encrypted = aesgcm.encrypt(iv, data_bytes, None)
    return iv, encrypted


def decrypt_bytes(iv, encrypted_bytes):
    key = _key_bytes()
    aesgcm = AESGCM(key)
    return aesgcm.decrypt(iv, encrypted_bytes, None)






