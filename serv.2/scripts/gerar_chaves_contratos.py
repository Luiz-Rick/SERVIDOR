"""Gera segredos em arquivo novo, fora do repositório; nunca imprime as chaves."""

import argparse
import base64
import json
import os
import secrets
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--arquivo", required=True)
    args = parser.parse_args()
    target = Path(args.arquivo).resolve()
    root = Path(__file__).resolve().parents[1]
    if target == root or root in target.parents:
        parser.error(
            "Guarde o arquivo de chaves fora do repositório, em local privado."
        )
    signing = Ed25519PrivateKey.generate()
    values = {
        "CONTRATOS_CHAVES_JSON": json.dumps(
            {"v1": base64.b64encode(secrets.token_bytes(32)).decode()}
        ),
        "CONTRATOS_CHAVE_ATIVA": "v1",
        "CONTRATOS_ASSINATURA_KID": "assinatura-v1",
        "CONTRATOS_ASSINATURA_CHAVE": base64.b64encode(
            signing.private_bytes_raw()
        ).decode(),
        "CONTRATOS_CHAVES_PUBLICAS_JSON": json.dumps(
            {
                "assinatura-v1": base64.b64encode(
                    signing.public_key().public_bytes_raw()
                ).decode()
            }
        ),
    }
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(values, output, indent=2)
    print(
        "Chaves criadas em arquivo novo. Configure os valores no gerenciador de segredos do backend e restrinja a ACL do arquivo ao operador."
    )


if __name__ == "__main__":
    main()
