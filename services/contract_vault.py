"""Criptografia autenticada por registro; sem fallback para chaves de login."""

import base64
import json
import os

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from config import ConfigurationError


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def decode_key(value):
    try:
        key = base64.b64decode(value, validate=True)
        if len(key) != 32:
            raise ValueError()
        return key
    except (ValueError, TypeError):
        raise ConfigurationError(
            "Chave de contratos inválida; use 32 bytes em base64."
        ) from None


def keyring():
    try:
        values = json.loads(os.getenv("CONTRATOS_CHAVES_JSON", "{}"))
        active = os.environ["CONTRATOS_CHAVE_ATIVA"]
        keys = {name: decode_key(value) for name, value in values.items()}
        if active not in keys:
            raise ValueError()
        return active, keys
    except (ValueError, KeyError, AttributeError):
        raise ConfigurationError(
            "Configure o cofre de contratos e sua chave ativa."
        ) from None


def seal(record_id, purpose, plaintext):
    active, keys = keyring()
    nonce = os.urandom(12)
    aad = f"locaja:contratos:v1:{record_id}:{purpose}".encode()
    cipher = AESGCM(keys[active]).encrypt(nonce, plaintext, aad)
    return canonical(
        {
            "v": 1,
            "kid": active,
            "nonce": base64.b64encode(nonce).decode(),
            "ciphertext": base64.b64encode(cipher).decode(),
        }
    )


def unseal(record_id, purpose, envelope):
    _, keys = keyring()
    try:
        value = json.loads(envelope)
        if value["v"] != 1:
            raise ValueError()
        aad = f"locaja:contratos:v1:{record_id}:{purpose}".encode()
        return AESGCM(keys[value["kid"]]).decrypt(
            base64.b64decode(value["nonce"], validate=True),
            base64.b64decode(value["ciphertext"], validate=True),
            aad,
        )
    except (InvalidTag, ValueError, KeyError, TypeError):
        raise ConfigurationError(
            "Evidência indisponível: integridade ou chave do cofre inválida."
        ) from None


def signing_key():
    kid = os.getenv("CONTRATOS_ASSINATURA_KID")
    if not kid:
        raise ConfigurationError("Configure a chave de autenticação dos contratos.")
    return kid, Ed25519PrivateKey.from_private_bytes(
        decode_key(os.getenv("CONTRATOS_ASSINATURA_CHAVE"))
    )


def signed_manifest(payload):
    kid, key = signing_key()
    payload = {**payload, "algoritmo": "Ed25519", "chave_id": kid}
    return {
        "dados": payload,
        "assinatura": base64.b64encode(key.sign(canonical(payload))).decode(),
    }


def public_keys():
    kid, key = signing_key()
    try:
        historical = json.loads(os.getenv("CONTRATOS_CHAVES_PUBLICAS_JSON", "{}"))
        for value in historical.values():
            decode_key(value)
        return {
            **historical,
            kid: base64.b64encode(key.public_key().public_bytes_raw()).decode(),
        }
    except (ValueError, AttributeError):
        raise ConfigurationError("Chaves públicas de contratos inválidas.") from None


def verify_manifest(manifest):
    try:
        payload = manifest["dados"]
        kid, current = signing_key()
        if payload["chave_id"] == kid:
            public = current.public_key()
        else:
            historical = json.loads(os.getenv("CONTRATOS_CHAVES_PUBLICAS_JSON", "{}"))
            public = Ed25519PublicKey.from_public_bytes(
                decode_key(historical[payload["chave_id"]])
            )
        public.verify(
            base64.b64decode(manifest["assinatura"], validate=True), canonical(payload)
        )
        return True
    except (InvalidSignature, ValueError, KeyError, TypeError):
        return False
