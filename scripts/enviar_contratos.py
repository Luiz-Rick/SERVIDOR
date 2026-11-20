"""Worker separado da API. Agendar --once a cada minuto ou manter o processo ativo."""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import app
from services.envio_email_contrato import deliver_one


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    with app.app_context():
        while True:
            sent = deliver_one()
            if args.once:
                return
            if not sent:
                time.sleep(10)


if __name__ == "__main__":
    main()
