"""Owner-token management.

  python -m jobs_mcp.tokens new         # print a fresh 256-bit token and its SHA-256 (store only the hash)
  python -m jobs_mcp.tokens hash        # read a token on stdin, print its SHA-256
  python -m jobs_mcp.tokens revoke-all  # delete every issued OAuth code/token (clients must re-authorize)
"""

import os
import secrets
import sys
from pathlib import Path

from .oauth import Store, sha256_hex


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "new":
        token = "avj_" + secrets.token_urlsafe(32)
        print(f"token:  {token}\nsha256: {sha256_hex(token)}")
        return 0
    if cmd == "hash":
        print(sha256_hex(sys.stdin.readline().strip()))
        return 0
    if cmd == "revoke-all":
        Store(Path(os.environ.get("MCP_STATE_DIR", "/data")) / "oauth.sqlite3").revoke_all()
        print("all OAuth codes and tokens revoked")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
