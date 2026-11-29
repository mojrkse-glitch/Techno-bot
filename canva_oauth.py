"""Refresh Canva OAuth credentials once per deployment and persist the rotated pair."""
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

import requests

import database

SETTINGS = ("CANVA_CLIENT_ID", "CANVA_CLIENT_SECRET", "CANVA_REFRESH_TOKEN")
TOKEN_URL = "https://api.canva.com/rest/v1/oauth/token"


def enabled():
    return any(os.getenv(name) for name in SETTINGS)


def access_token():
    if not enabled():
        return os.environ["CANVA_ACCESS_TOKEN"]

    import fcntl

    client_id, client_secret, seed = (os.environ[name] for name in SETTINGS)
    seed_id = hashlib.sha256(f"{client_id}\0{seed}".encode()).hexdigest()
    directory = Path(database.DB_PATH).parent / ".cv-private"
    directory.mkdir(mode=0o700, exist_ok=True)
    cache_path = directory / "canva-oauth.json"

    with (directory / "canva-oauth.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            cached = {}
        if cached.get("seed_id") == seed_id:
            if cached["expires_at"] > time.time() + 120:
                return cached["access_token"]
            refresh = cached["refresh_token"]
        else:
            refresh = seed

        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                         delete=False) as temporary:
            temporary_path = Path(temporary.name)
            try:
                with requests.post(TOKEN_URL, auth=(client_id, client_secret),
                                   data={"grant_type": "refresh_token", "refresh_token": refresh},
                                   timeout=(3, 12), allow_redirects=False) as response:
                    response.raise_for_status()
                    if not 200 <= response.status_code < 300:
                        raise ValueError("Unexpected Canva OAuth response")
                    result = response.json()
                access = result["access_token"]
                rotated = result["refresh_token"]
                expires_in = result["expires_in"]
                if (not isinstance(access, str) or not access or not isinstance(rotated, str) or not rotated
                        or type(expires_in) is not int or expires_in <= 0):
                    raise ValueError("Invalid Canva OAuth token response")
                updated = {"seed_id": seed_id, "access_token": access, "refresh_token": rotated,
                           "expires_at": time.time() + expires_in}
                json.dump(updated, temporary)
                temporary.flush()
                os.fsync(temporary.fileno())
                temporary_path.replace(cache_path)
            finally:
                temporary_path.unlink(missing_ok=True)
        return access
