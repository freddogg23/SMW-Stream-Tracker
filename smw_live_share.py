"""Opt-in Twitch live sharing. The UI receives status, never OAuth tokens."""

from __future__ import annotations

import json
import math
import re
import secrets
import threading
import time
from http.client import HTTPException
from urllib import error, parse, request


_TWITCH = "https://id.twitch.tv/oauth2"
_HEARTBEAT = 20
_MIN_INTERVAL = 4
_PAUSE_GRACE = 1
_FRESH_SECONDS = 55  # community_learning_service/src/live.js
_STOCK_PREFIX = "Super Mario World - "


class _Failure(RuntimeError):
    def __init__(self, status=0, reason=""):
        super().__init__("The live sharing service is unavailable.")
        self.status = status
        self.reason = reason


class _NoRedirect(request.HTTPRedirectHandler):
    # Never forward authorization headers or POST data to a redirect target.
    def redirect_request(self, *args):
        return None


def _api(base_url):
    origin = parse.urlsplit(base_url)
    if (origin.scheme != "https" or not origin.hostname or origin.username is not None
            or origin.query or origin.fragment or origin.path not in ("", "/")):
        raise ValueError("Live sharing needs an HTTPS service address.")
    return base_url.rstrip("/") + "/v1/live"


def _request(url, *, form=None, payload=None, token=None):
    # Identify the desktop app consistently with the game music service.
    # The default urllib agent receives HTTP 403 from the production Worker.
    headers = {"Accept": "application/json", "User-Agent": "SMWStreamTracker"}
    body = None
    if form is not None:
        body = parse.urlencode(form).encode("ascii")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = request.Request(url, data=body, headers=headers)
    try:
        with request.build_opener(_NoRedirect()).open(req, timeout=6) as response:
            raw = response.read(32769)
        if len(raw) > 32768:
            raise _Failure()
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise _Failure()
        return result
    except error.HTTPError as exc:
        reason = ""
        with exc:
            if url == _TWITCH + "/token":
                try:
                    detail = json.loads(exc.read(4096))
                    reason = detail.get("message") or detail.get("error")
                except (OSError, ValueError, AttributeError):
                    pass
        raise _Failure(exc.code, reason) from None
    except (HTTPException, OSError, ValueError, RecursionError):
        raise _Failure() from None


def _login(value):
    if not isinstance(value, str) or not re.fullmatch("[a-zA-Z0-9_]{1,25}", value):
        raise ValueError("Enter a Twitch channel name.")
    return value.lower()


_PRIVATE_LABEL = re.compile(
    r"\\|(?:^|\s)(?:\.{0,2}|~|[a-z]:)/|//|www\.|"
    r"\b\w+\.(?:com|net|org|tv|gg|io|co|sfc|smc|zip|spc)\b|"
    r"(?:https?|file|mailto|data|javascript):", re.IGNORECASE
)


def _title(value):
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= 160
            or not value.isprintable() or _PRIVATE_LABEL.search(value)):
        raise ValueError("Invalid live title.")
    return value.strip()


def _state(value):
    """Copy only the public fields. Never forward tracker data wholesale."""
    if value is None:
        return None
    required = {"hack", "rom", "level", "room", "slot", "song"}
    if not isinstance(value, dict):
        raise ValueError("Invalid live state.")
    areas = value.keys() & {"overworld", "title_screen"}
    if len(areas) > 1 or value.keys() - areas != required:
        raise ValueError("Invalid live state.")
    rom = value["rom"]
    if not isinstance(rom, str) or not re.fullmatch("[a-fA-F0-9]{16}", rom):
        raise ValueError("Invalid ROM fingerprint.")
    result = {"hack": _title(value["hack"]), "rom": rom.lower(), "song": None}
    for field, maximum in (("level", 511), ("room", 65535), ("slot", 255)):
        number = value[field]
        if type(number) is not int or not 0 <= number <= maximum:
            raise ValueError("Invalid live game position.")
        result[field] = number
    for area in areas:
        if (value[area] is not True or result["level"] or result["room"]
                or not 1 <= result["slot"] <= 254):
            raise ValueError("Invalid non-level music position.")
        result[area] = True
    song = value["song"]
    if song is not None:
        if not isinstance(song, dict):
            raise ValueError("Invalid live song.")
        if set(song) == {"title", "stock"}:
            title = _title(song["title"])
            if (song["stock"] is not True or not song["title"].startswith(_STOCK_PREFIX)
                    or not title[len(_STOCK_PREFIX):].strip()):
                raise ValueError("Invalid stock song.")
            result["song"] = {"title": title, "stock": True}
        elif set(song) == {"title", "submission_id"}:
            sid = song["submission_id"]
            if not isinstance(sid, str) or not re.fullmatch("[1-9][0-9]{0,11}", sid):
                raise ValueError("Invalid song ID.")
            result["song"] = {"title": _title(song["title"]), "submission_id": sid}
        else:
            raise ValueError("Invalid live song.")
    return result


def fetch_channel(base_url, channel, delay=0):
    """Fetch one public snapshot synchronously, outside the Tk thread."""
    if not isinstance(channel, str):
        raise ValueError("Enter a Twitch channel name.")
    login = _login(channel.strip().removeprefix("@"))
    if type(delay) is not int or not 0 <= delay <= 120:
        raise ValueError("Enter a delay from 0 to 120 seconds.")
    data = _request(f"{_api(base_url)}/channel/{login}?delay={delay}")
    try:
        age = data["age_seconds"]
        if (data["ok"] is not True or _login(data["channel"]) != login
                or type(age) not in (int, float) or age < 0 or not math.isfinite(age)):
            raise ValueError()
        if data["state"] is not None and not delay <= age < delay + _FRESH_SECONDS:
            raise ValueError()
        return {"ok": True, "channel": login, "state": _state(data["state"]), "age_seconds": age}
    except (KeyError, ValueError, OverflowError):
        raise RuntimeError("Invalid live channel response.") from None


def _client_id(api):
    client_id = _request(api + "/config")["client_id"]
    if not isinstance(client_id, str) or not re.fullmatch("[a-zA-Z0-9]{1,128}", client_id):
        raise ValueError()
    return client_id


def _device_login(api, stopped, report):
    client_id = _client_id(api)
    if stopped.is_set():
        return
    # Public device flow needs no secret or privileged Twitch permissions.
    form = {"client_id": client_id, "scopes": ""}
    device = _request(_TWITCH + "/device", form=form)
    uri, code = device["verification_uri"], device["user_code"]
    target = parse.urlsplit(uri)
    if (target.scheme != "https" or target.netloc not in ("www.twitch.tv", "twitch.tv")
            or target.path.rstrip("/") != "/activate" or not re.fullmatch("[A-Za-z0-9-]{1,32}", code)):
        raise ValueError()
    interval = max(1, int(device["interval"]))
    deadline = time.monotonic() + int(device["expires_in"])
    report("Approve sharing on Twitch.", verification_uri=uri, user_code=code)
    poll = dict(form, device_code=device["device_code"],
                grant_type="urn:ietf:params:oauth:grant-type:device_code")
    while not stopped.wait(interval):
        if time.monotonic() >= deadline:
            raise _Failure(400)
        try:
            return client_id, _request(_TWITCH + "/token", form=poll)
        except _Failure as exc:
            if exc.reason == "slow_down" or exc.status == 429:
                interval += 5
            elif exc.reason != "authorization_pending" and 0 < exc.status < 500:
                raise


def _refresh_tokens(client_id, refresh_token):
    return _request(_TWITCH + "/token", form={
        "client_id": client_id, "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    })


class _Publisher:
    """All network traffic for one login runs serially on its daemon."""

    def __init__(self, api, client_id, tokens, *, expected_login="", on_rotation=None):
        self.api = api
        self.client_id = client_id
        self.channel = expected_login
        self.on_rotation = on_rotation
        self.session = ""
        self.sequence = 0
        self._validate(tokens)

    def _validate(self, tokens):
        access = tokens["access_token"]
        identity = _request(_TWITCH + "/validate", token=access)
        login = _login(identity["login"])
        if (identity["client_id"] != self.client_id or (self.channel and login != self.channel)
                or identity.get("scopes")):
            raise ValueError()
        self.channel = login
        self.tokens = tokens
        lifetime = int(identity.get("expires_in", 3600))
        self.next_validation = time.monotonic() + min(3550, max(5, lifetime))

    def refresh(self):
        try:
            tokens = _refresh_tokens(self.client_id, self.tokens["refresh_token"])
            if self.on_rotation:
                self.on_rotation(self.client_id, self.channel, tokens)
            self._validate(tokens)
        except (_Failure, ValueError) as exc:
            # Only a definitive rejection invalidates a saved login. A
            # connection loss after rotation must leave the successor intact.
            if self.on_rotation and (isinstance(exc, ValueError) or exc.status in (400, 401)):
                self.on_rotation(self.client_id, self.channel, None)
            raise

    def validate(self):
        self._validate(self.tokens)

    def send(self, state, *, pause=False):
        if not self.session:
            if state is None:
                return
            self.session = secrets.token_hex(16)
            self.sequence = 0
        self.sequence += 1
        body = {"session": self.session, "sequence": self.sequence, "state": state}
        if pause:
            body["pause"] = True
        answer = _request(self.api + "/publish", payload=body, token=self.tokens["access_token"])
        if answer.get("ok") is not True or _login(answer["channel"]) != self.channel:
            raise ValueError()
        if state is None and not pause:
            self.session = ""


def _status(enabled=False, message="Sharing is off.", verification_uri="", user_code="", channel=""):
    return dict(enabled=enabled, message=message, verification_uri=verification_uri,
                user_code=user_code, channel=channel)


class LiveSharing:
    """Tk-facing nonblocking controls. A restart waits for the old clear off-thread."""

    def __init__(self, base_url, *, credentials=None):
        self._base_url = base_url
        self._credentials = credentials
        self._login_generation = 0
        self._notice = ""
        saved = self._load_login() or {}
        self._saved_login = saved.get("login", "")
        self._resume = saved.get("resume_sharing") is True
        self._lock = threading.Lock()
        self._thread = None
        self._status = _status()
        self._closed = False

    def status(self):
        with self._lock:
            status = self._status.copy()
            if self._credentials:
                status.update(saved_login=self._saved_login, login_notice=self._notice)
            return status

    def _load_login(self):
        if self._credentials:
            try:
                return self._credentials.load()
            except (ValueError, OSError):
                self._notice = "Windows couldn't read the saved login. You can sign in again."
        return None

    def _remember(self, generation, client_id, login, tokens, *, verified=False):
        # Public device grants rotate on every refresh. Save the replacement
        # even if Stop was pressed mid-request. Forget always takes precedence.
        with self._lock:
            if self._credentials is None or generation != self._login_generation:
                return
            if tokens is None:
                self._clear_login()
                return
            if verified:
                if not self._status["enabled"]:
                    return
                self._resume = True
            record = dict(client_id=client_id, login=login, refresh_token=tokens.get("refresh_token"))
            if self._resume:
                record["resume_sharing"] = True
            try:
                self._credentials.save(record)
            except (ValueError, OSError):
                self._notice = "Windows couldn't save this login. Sign in again next time."
            else:
                self._saved_login = login
                self._notice = ""

    def _clear_login(self):
        if self._credentials:
            try:
                self._credentials.clear()
            except OSError:
                self._notice = "Windows couldn't remove the saved login. Try Forget Twitch Login again."
            else:
                self._saved_login = self._notice = ""
                self._resume = False

    def _disable_resume(self):
        # Called under the same lock as token rotation. A late response must
        # retain the new token without re-enabling a checkbox the user cleared.
        if not self._resume or not self._credentials:
            return
        self._resume = False
        try:
            saved = self._credentials.load()
            if saved and saved["login"] == self._saved_login and saved.pop("resume_sharing", False):
                self._credentials.save(saved)
        except (ValueError, OSError):
            # Prefer requiring a new login to publishing after an opt-out.
            self._clear_login()
            if self._saved_login:
                self._notice = "Windows couldn't turn off sharing for next launch. Try Forget Twitch Login."

    def forget(self):
        """Stop publishing and remove only this app's local sign-in."""
        with self._lock:
            self._login_generation += 1
            self._stop_locked()
            self._disable_resume()
            self._clear_login()

    def resume(self):
        """Restore an explicit opt-in only. Never initiate device approval in the background."""
        self.start(resume_only=True)

    def start(self, *, resume_only=False):
        with self._lock:
            if self._closed or self._status["enabled"] or (resume_only and not self._resume):
                return
            self._status = _status(True, "Connecting to Twitch…")
            self._state = None
            self._pause_at = 0
            self._stop = threading.Event()
            self._wake = threading.Event()
            self._thread = threading.Thread(
                target=self._run, args=(self._thread, self._stop, self._wake, self._login_generation, resume_only),
                name="Live sharing", daemon=True,
            )
            self._thread.start()

    def update(self, state_or_none):
        with self._lock:
            if not self._status["enabled"]:
                return
            try:
                state = _state(state_or_none)
            except ValueError:
                state = None
            if state != self._state:
                self._state = state
                if state is None:
                    self._pause_at = time.monotonic() + _PAUSE_GRACE
                self._wake.set()

    def stop(self):
        with self._lock:
            self._stop_locked()
            self._disable_resume()

    def _stop_locked(self):
        if self._thread:
            self._stop.set()
            self._wake.set()
            self._state = None
        self._status = _status()

    def close(self):
        with self._lock:
            self._closed = True
            self._stop_locked()  # Quit clears the public session but keeps the user's choice.
        if self._thread:
            self._thread.join(timeout=0.75)

    def _connect(self, api, stopped, report, generation, *, resume_only=False):
        def remember(client_id, login, tokens):
            self._remember(generation, client_id, login, tokens)

        saved = self._load_login()
        if resume_only and (not saved or saved.get("resume_sharing") is not True
                            or saved["login"] != self._saved_login):
            report("Check sharing to sign in to Twitch again.", enabled=False)
            return None
        if saved and not stopped.is_set():
            client_id = _client_id(api)
            if stopped.is_set():
                return None
            if saved["client_id"] == client_id:
                try:
                    tokens = _refresh_tokens(client_id, saved["refresh_token"])
                    # The old token is now spent. Preserve its successor across
                    # a temporary validation outage, bound to the same account.
                    remember(client_id, saved["login"], tokens)
                    publisher = _Publisher(api, client_id, tokens, expected_login=saved["login"],
                                           on_rotation=remember)
                    if not saved.get("resume_sharing") and not stopped.is_set():
                        self._remember(generation, client_id, publisher.channel, tokens, verified=True)
                    return publisher
                except _Failure as exc:
                    if exc.status not in (400, 401):
                        raise
                except ValueError:
                    # Different login, scopes or Twitch application.
                    pass
            with self._lock:
                if generation == self._login_generation:
                    self._clear_login()
        if stopped.is_set():
            return None
        if resume_only:
            report("Twitch needs a new sign-in. Check sharing to reconnect.", enabled=False)
            return None
        login = _device_login(api, stopped, report)
        if not login or stopped.is_set():
            return None
        report("Verifying Twitch login…")
        publisher = _Publisher(api, *login, on_rotation=remember)
        if not stopped.is_set():
            self._remember(generation, publisher.client_id, publisher.channel, publisher.tokens, verified=True)
        return publisher

    def _run(self, previous, stopped, wake, generation, resume_only):
        def report(message, enabled=True, **details):
            with self._lock:
                if not stopped.is_set():
                    self._status = _status(enabled, message, **details)

        publisher = None
        if previous:
            previous.join()
        if stopped.is_set():
            return
        try:
            api = _api(self._base_url)
            while not stopped.is_set():
                try:
                    publisher = self._connect(api, stopped, report, generation, resume_only=resume_only)
                    break
                except _Failure as exc:
                    if not resume_only or (exc.status not in (0, 429) and exc.status < 500):
                        raise
                    report("Waiting to reconnect to Twitch. Retrying in 30 seconds…")
                    stopped.wait(30)
            if not publisher or stopped.is_set():
                return
            self._share(publisher, stopped, wake, report)
        except _Failure as error:
            if not publisher and error.status == 404:
                report("Live sharing is not enabled on the server yet.", enabled=False)
            elif error.status in (0, 429) or error.status >= 500:
                report("Sharing unavailable. Check your connection and try again.", enabled=False)
            else:
                report("Sharing unavailable. Check your connection and sign in again.", enabled=False)
        except Exception:
            # Never render exception text, device codes or HTTP bodies in errors.
            report("Sharing unavailable. Check the service and sign in again.", enabled=False)
        finally:
            if publisher and publisher.session:
                try:
                    publisher.send(None)
                except Exception:
                    pass  # Best effort on exit. The server also expires stale sessions.

    def _share(self, publisher, stopped, wake, report):
        def status(message):
            report(message, channel=publisher.channel)

        waiting = "Connected. Waiting for a supported game."
        status(waiting)
        sent = None
        next_post = heartbeat = retry = 0
        refreshed = False
        while not stopped.is_set():
            with self._lock:
                wake.clear()
                current, pause_at = self._state, self._pause_at
            now = time.monotonic()
            due = math.inf
            # A pause is a timestamped sample, preserving history for delayed
            # viewers. Only an explicit stop (or worker exit) ends the session.
            if current is not None or publisher.session:
                due = max(next_post, heartbeat if current == sent else 0)
                if current is None:
                    due = max(due, pause_at)
            delay = max(retry, min(due, publisher.next_validation)) - now
            if delay > 0:
                wake.wait(delay)
                continue
            try:
                if now >= publisher.next_validation:
                    publisher.validate()
                    status(waiting if not sent else "Sharing game details with viewers.")
                    continue
                if stopped.is_set() or wake.is_set():
                    continue
                next_post = now + _MIN_INTERVAL
                # A timeout may mean the server accepted the sample and the
                # response was lost. Always resync even if play reverted.
                heartbeat = 0
                publisher.send(current, pause=current is None)
                sent = current
                heartbeat = now + _HEARTBEAT
                refreshed = False
                if not wake.is_set():
                    status(waiting if current is None else "Sharing game details with viewers.")
            except _Failure as exc:
                if exc.status == 401 and not refreshed:
                    refreshed = True
                    publisher.refresh()
                    if not publisher.session:
                        refreshed = False
                        status(waiting)
                elif exc.status in (0, 429) or exc.status >= 500:
                    retry = time.monotonic() + (15 if exc.status == 429 else 5)
                    status("Sharing interrupted. Retrying…")
                else:
                    raise
