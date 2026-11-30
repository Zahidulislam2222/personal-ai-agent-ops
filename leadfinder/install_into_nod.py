"""Upload the lead finder files to Nod and send the setup or update message built from SCHEDULE.md.

Usage:
  NOD_URL=https://<your nod address> NOD_TOKEN=<server token> \
    python -I install_into_nod.py --setup|--update [--dry-run] [--timeout SECONDS]

NOD_TOKEN is Nod's server authentication token (kept in the private CREDENTIALS.md). It is sent only as an
Authorization header to NOD_URL and never printed. The script prints the local SHA-256 of each uploaded
file; Nod is asked to reply with `leadfinder.py status`, whose `sha256` block must match (project rule 4).
Running --setup twice does not add a copy: Nod keeps an existing active schedule with the same name.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import importlib.util
import json
import os
import re
import sys
import urllib.parse
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEDULE_NAME = "Lead finder"


def _reported_files() -> tuple[str, ...]:
    """The files to upload are the ones `leadfinder.py status` hashes, so the list is kept in one place."""
    spec = importlib.util.spec_from_file_location("leadfinder", HERE / "leadfinder.py")
    if spec is None or spec.loader is None:
        raise SystemExit("cannot load leadfinder.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return tuple(str(name) for name in module.REPORTED_FILES)


FILES = _reported_files()


def schedule_part(marker: str) -> str:
    text = (HERE / "SCHEDULE.md").read_text(encoding="utf-8")
    m = re.search(rf"<!-- {marker}-START -->\n(.*?)<!-- {marker}-END -->", text, re.DOTALL)
    if not m:
        raise SystemExit(f"SCHEDULE.md has no {marker} markers")
    return m.group(1).strip()


def local_hashes() -> dict[str, str]:
    return {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest() for name in FILES}


def chat_message(update: bool) -> str:
    names = ", ".join(f"`{name}`" for name in FILES)
    save = (f"Save the {len(FILES)} attached files in your workspace folder `shared/leadfinder/` with the same names "
            f"({names}), replacing any older copies byte for byte but keeping "
            "the `shared/leadfinder/state/` folder. Then run `python3 -I shared/leadfinder/leadfinder.py status` "
            "and reply with its complete JSON output.")
    if update:
        step2 = (f'Change the work instruction of my existing recurring schedule "{SCHEDULE_NAME}" to exactly the '
                 "text below. Keep its name and timing.")
    else:
        step2 = (f'Create a recurring schedule named "{SCHEDULE_NAME}" that runs {schedule_part("TIMING")}, '
                 "with exactly the instruction below.")
    verb = "update" if update else "set up"
    return f'Please {verb} my lead finder. Two steps:\n\n1. {save}\n\n2. {step2}\n\n"{schedule_part("INSTRUCTION")}"'


def multipart(path: Path, boundary: str) -> bytes:
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
            "Content-Type: text/plain\r\n\r\n").encode()
    return head + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()


class Nod:
    def __init__(self, base: str, token: str, timeout: float):
        u = urllib.parse.urlsplit(base.rstrip("/"))
        if u.scheme != "https" or not u.hostname:
            raise SystemExit("NOD_URL must be https://host")
        self.host, self.port, self.token, self.timeout = u.hostname, u.port, token, timeout

    def call(self, method: str, path: str, body: bytes | None = None, ctype: str = "application/json") -> object:
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=self.timeout)
        try:
            headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
            if body is not None:
                headers["Content-Type"] = ctype
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
        finally:
            conn.close()
        if resp.status >= 400:
            raise SystemExit(f"{method} {path} -> HTTP {resp.status}: {data[:300].decode(errors='replace')}")
        return json.loads(data or b"null")

    def upload(self, path: Path) -> str:
        boundary = uuid.uuid4().hex
        result = self.call("POST", "/api/uploads", multipart(path, boundary), f"multipart/form-data; boundary={boundary}")
        if not isinstance(result, dict) or "id" not in result:
            raise SystemExit(f"unexpected upload reply for {path.name}")
        return str(result["id"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--setup", action="store_true", help="create the schedule")
    mode.add_argument("--update", action="store_true", help="replace the files and the existing schedule's instruction")
    parser.add_argument("--dry-run", action="store_true", help="show what would be sent, contact nothing")
    parser.add_argument("--timeout", type=float, default=60.0, help="seconds per API call (default 60)")
    args = parser.parse_args(argv)
    message = chat_message(args.update)
    if args.dry_run:
        print(json.dumps({"files": local_hashes(), "message_chars": len(message)}, indent=1))
        print(message)
        return 0
    base, token = os.environ.get("NOD_URL", ""), os.environ.get("NOD_TOKEN", "")
    if not base or not token:
        raise SystemExit("set NOD_URL and NOD_TOKEN")
    nod = Nod(base, token, args.timeout)
    nod.call("GET", "/api/health")
    ids = [nod.upload(HERE / name) for name in FILES]
    sent = nod.call("POST", "/api/messages",
                    json.dumps({"text": message, "attachmentIds": ids, "clientMessageId": str(uuid.uuid4())}).encode())
    print(json.dumps({"uploaded": dict(zip(FILES, ids, strict=True)), "local_sha256": local_hashes(),
                      "message": sent}, indent=1, default=str)[:3000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
