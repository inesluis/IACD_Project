"""NFR-03: a failing weather source leaves a signal that names its cause.

Run from the repository root:  python -m docs.validacao.validar_nfr03
Needs the local database (docker compose --profile local-db up -d db). The
internet is cut for this process only, by pointing it at a proxy that does not
exist, and nothing is written.
"""
import os
import sys
import tempfile

LOCAL = "postgresql://solarcast:solarcast@localhost:5432/solarcast"
os.environ.update(DATABASE_URL=LOCAL, HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9",
                  NO_PROXY="localhost,127.0.0.1")
sys.path.insert(0, os.getcwd())

from fastapi import HTTPException  # noqa: E402

from backend.app import main  # noqa: E402

# The weather client caches answers in ./.cache: an empty folder forces a real request.
os.chdir(tempfile.mkdtemp())
try:
    main.fetch_forecast()
except HTTPException as error:
    print(f"API answer: HTTP {error.status_code} - {error.detail}")
    print("NFR-03 weather source failure: signalled")
else:
    print("NFR-03 weather source failure: NOT signalled")
    sys.exit(1)
