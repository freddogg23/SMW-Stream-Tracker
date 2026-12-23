"""Claim or finish a shared catalog refresh from GitHub Actions."""

import json
import os
import re
import sys
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


ENDPOINT = (
    "https://smw-stream-tracker-community-learning."
    "smw-stream-tracker-community-learning.workers.dev/v1/admin/music/refresh"
)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def send(document, token):
    request = Request(
        ENDPOINT, method="POST", data=json.dumps(document).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "SMW-Stream-Tracker-Catalog-Updater/1.0"},
    )
    opener = build_opener(_NoRedirect())
    # A lost claim response must not start a build. A completion can safely
    # be retried for the same lease after a transient failure.
    attempts = 3 if document["operation"] == "finish" else 1
    for attempt in range(attempts):
        try:
            with opener.open(request, timeout=20) as response:
                raw = response.read(65537)
            if len(raw) > 65536:
                raise ValueError()
            result = json.loads(raw)
            if not isinstance(result, dict) or result.get("ok") is not True:
                raise ValueError()
            return result
        except HTTPError as error:
            error.close()
            if error.code not in (429, 500, 502, 503, 504) or attempt + 1 == attempts:
                raise
        except (OSError, HTTPException):
            if attempt + 1 == attempts:
                raise
        time.sleep(2 ** attempt)


def main(args):
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    token = os.environ.get("MUSIC_CATALOG_UPDATE_TOKEN", "").strip()
    if (not token or not re.fullmatch("[0-9]+", run_id) or not re.fullmatch("[0-9]+", attempt)
            or args not in (["claim"], ["finish", "true"], ["finish", "false"])):
        print("Missing or invalid music refresh configuration.", file=sys.stderr)
        return 1

    document = {"operation": args[0], "run_id": f"{run_id}-{attempt}"}
    if args[0] == "finish":
        document["success"] = args[1] == "true"
    try:
        result = send(document, token)
        if args[0] == "claim":
            if type(result.get("claimed")) is not bool:
                raise ValueError()
            print("claimed=" + ("true" if result["claimed"] else "false"))
            print(f"attempt={attempt}")
    except (OSError, HTTPException, ValueError, RecursionError):
        # Neither exception text nor server data belongs in Actions output.
        print("The shared music refresh service did not confirm the operation.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
