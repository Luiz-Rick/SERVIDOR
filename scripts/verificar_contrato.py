"""Verificação offline com chave pública obtida previamente de fonte confiável."""

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.cofre_contratos import canonical


def verify(pdf, manifest, public_key):
    payload = manifest["dados"]
    if (
        payload.get("algoritmo") != "Ed25519"
        or hashlib.sha256(pdf).hexdigest() != payload["sha256_pdf"]
    ):
        return False
    try:
        Ed25519PublicKey.from_public_bytes(
            base64.b64decode(public_key, validate=True)
        ).verify(
            base64.b64decode(manifest["assinatura"], validate=True), canonical(payload)
        )
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--manifesto", required=True)
    parser.add_argument(
        "--chaves-publicas",
        required=True,
        help="Arquivo JSON obtido do endpoint /contratos/chaves-publicas por canal confiável.",
    )
    args = parser.parse_args()
    try:
        pdf = Path(args.pdf).read_bytes()
        manifest = json.loads(Path(args.manifesto).read_text(encoding="utf-8"))
        keys = json.loads(Path(args.chaves_publicas).read_text(encoding="utf-8"))[
            "chaves"
        ]
        valid = verify(pdf, manifest, keys[manifest["dados"]["chave_id"]])
    except (ValueError, KeyError, TypeError, OSError):
        valid = False
    print(
        "Contrato e manifesto íntegros para a chave informada."
        if valid
        else "Verificação inválida."
    )
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
