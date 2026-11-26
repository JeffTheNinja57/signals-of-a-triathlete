"""Garmin Connect Personal API ingest (ApiKey -> 24 h access token -> read-only GETs).

Docs: developer.garmin.com/gc-developer-program/personal/ (OpenAPI 3.0.1, server personal.connectapi.garmin.com).
Never prints, logs or stores the key file's contents or the token in any output.
The token lives only in ~/.config/triathlon/garmin_personal_token.json (chmod 600).

Commands
  python3 garmin_ingest.py status                 # where things stand (no secrets)
  python3 garmin_ingest.py token                  # exchange the key for a fresh access token
  python3 garmin_ingest.py pull [--days 14]       # pull the last N days of everything
  python3 garmin_ingest.py pull --since 2025-01-01  # backfill from a date (chunked to each endpoint's max range)

Data lands in training_data/garmin_personal/<endpoint>/<start>_<end>.json.
Status is written to training_data/garmin_status.json for the dashboard.
"""
import json, os, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.join(HERE, "garmin_key.txt")   # legacy fallback; prefer GARMIN_API_KEY or the Keychain
KEYCHAIN_SERVICE = "garmin-personal-api"
DATA = os.path.join(HERE, "training_data", "garmin_personal")
STATUS = os.path.join(HERE, "training_data", "garmin_status.json")
CONF = os.path.expanduser("~/.config/triathlon")
TOKEN = os.path.join(CONF, "garmin_personal_token.json")

BASE = "https://personal.connectapi.garmin.com"
TOKEN_URL = BASE + "/personalapitoken-service/personal-api/personal-api-key/token"

# endpoint, max days per call, how the range is passed
RANGED = [
    ("dailysummaries", "/usersummary-service/v2/dailysummaries", 31, "query"),   # documented 1 year, but long ranges return HTTP 500
    ("sleep", "/sleep-service/sleep/dailySleepSummariesByDate", 31, "query"),
    ("hrv", "/hrv-service/hrv/daily/{a}/{b}", 31, "path"),
    ("bodybattery", "/wellness-service/wellness/bodyBattery/reports/daily", 31, "query"),
    ("stress", "/usersummary-service/stats/stress/daily/{a}/{b}", 28, "path"),
    ("steps", "/usersummary-service/stats/steps/daily/{a}/{b}", 28, "path"),
    ("hydration", "/usersummary-service/stats/hydration/daily/{a}/{b}", 28, "path"),
    ("weight", "/weight-service/weight/range/{a}/{b}", 365, "path"),
    ("wellnessactivity", "/wellnessactivity-service/activity/summary/range/{a}/{b}", 31, "path"),
]
SINGLE = [("hrzones", "/biometric-service/heartRateZones/v2"), ("profile", "/userprofile-service/userprofile/settings")]

_SECRETS = []


def scrub(text):
    text = str(text)
    for s in _SECRETS:
        if s and len(s) >= 6:
            text = text.replace(s, "[redacted]")
    return text


def write_status(state, detail="", **extra):
    os.makedirs(os.path.dirname(STATUS), exist_ok=True)
    prev = {}
    if os.path.exists(STATUS):
        try:
            prev = json.load(open(STATUS))
        except Exception:
            prev = {}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    st = {"checked_at": now, "state": state, "detail": scrub(detail), "api": "Garmin Connect Personal API",
          "changed": prev.get("state") != state, "last_ok": now if state == "ok" else prev.get("last_ok"),
          "last_sync_day": prev.get("last_sync_day")}
    st.update(extra)
    json.dump(st, open(STATUS, "w"), indent=1)
    print(json.dumps(st, indent=1))
    return st


def read_key():
    """The key from $GARMIN_API_KEY, else the macOS Keychain, else the legacy key file."""
    k = os.environ.get("GARMIN_API_KEY", "").strip()
    if not k:
        try:
            k = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
                               capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            k = ""
    if not k and os.path.exists(KEY_FILE):
        k = open(KEY_FILE).read().strip()
    _SECRETS.append(k)
    return k or None


def http(method, url, headers, body=None):
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            if r.status == 204 or not raw:
                return r.status, None
            try:
                return r.status, json.loads(raw)
            except ValueError:
                return r.status, raw.decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, scrub(e.read().decode(errors="replace")[:300])
    except Exception as e:
        return 0, scrub(repr(e))[:300]


def save_token(tok):
    os.makedirs(CONF, exist_ok=True)
    os.chmod(CONF, 0o700)
    fd = os.open(TOKEN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(tok, f)


def _token_value(resp):
    if isinstance(resp, str):
        return resp.strip().strip('"') or None
    if isinstance(resp, dict):
        for k in ("access_token", "accessToken", "token", "personalApiToken"):
            if resp.get(k):
                return resp[k]
    return None


def get_token(force=False):
    if not force and os.path.exists(TOKEN):
        t = json.load(open(TOKEN))
        _SECRETS.append(t.get("token", ""))
        if time.time() < t.get("expires_at", 0) - 3600:
            return t["token"], None
    key = read_key()
    if not key:
        return None, ("no_key", "no Garmin key: set GARMIN_API_KEY or add it to the Keychain (service garmin-personal-api)")
    st, resp = http("POST", TOKEN_URL, {"Authorization": f"ApiKey {key}", "Accept": "*/*"})   # an explicit JSON Accept gets HTTP 406
    tok = _token_value(resp) if st in (200, 201) else None
    if not tok:
        state = "key_rejected" if st in (401, 403) else "token_failed"
        hint = " The key may have expired: create a new one on Garmin Connect's Personal API Key page." if st in (401, 403) else ""
        return None, (state, f"Token endpoint returned HTTP {st}.{hint}")
    _SECRETS.append(tok)
    ttl = int(resp.get("expires_in", 86400)) if isinstance(resp, dict) else 86400
    save_token({"token": tok, "obtained_at": int(time.time()), "expires_at": int(time.time()) + ttl})
    return tok, None


def _chunks(start, end, days):
    a = start
    while a <= end:
        b = min(end, a + timedelta(days=days - 1))
        yield a, b
        a = b + timedelta(days=1)


def pull(start, end):
    tok, err = get_token()
    if err:
        return write_status(*err)
    hdr = {"Authorization": f"Bearer {tok}", "Accept": "application/json"}
    counts, errors = {}, {}
    for name, path, maxd, mode in RANGED:
        n = 0
        for a, b in _chunks(start, end, maxd):
            if mode == "path":
                url = BASE + path.format(a=a.isoformat(), b=b.isoformat())
            else:
                url = BASE + path + "?" + urllib.parse.urlencode({"startDate": a.isoformat(), "endDate": b.isoformat()})
            st, body = http("GET", url, hdr)
            if st == 401:                                   # token died early: one fresh exchange
                tok, err = get_token(force=True)
                if err:
                    return write_status(*err)
                hdr["Authorization"] = f"Bearer {tok}"
                st, body = http("GET", url, hdr)
            if st not in (200, 204):
                errors[name] = f"HTTP {st}: {str(body)[:140]}"
                continue
            if body:
                os.makedirs(os.path.join(DATA, name), exist_ok=True)
                json.dump(body, open(os.path.join(DATA, name, f"{a}_{b}.json"), "w"))
                n += len(body) if isinstance(body, list) else 1
            time.sleep(0.3)
        counts[name] = n
    # activities (Garmin's own list: training effect, VO2max per activity, etc.), paginated
    acts, startn = [], 0
    while True:
        url = BASE + "/activitylist-service/activities/search/activities?" + urllib.parse.urlencode(
            {"start": startn, "limit": 99, "startDate": start.isoformat(), "endDate": end.isoformat()})
        st, body = http("GET", url, hdr)
        if st != 200 or not isinstance(body, list) or not body:
            if st not in (200, 204):
                errors["activities"] = f"HTTP {st}: {str(body)[:140]}"
            break
        acts += body
        startn += len(body)
        if len(body) < 99:
            break
    if acts:
        os.makedirs(os.path.join(DATA, "activities"), exist_ok=True)
        json.dump(acts, open(os.path.join(DATA, "activities", f"{start}_{end}.json"), "w"))
    counts["activities"] = len(acts)
    for name, path in SINGLE:
        st, body = http("GET", BASE + path, hdr)
        if st == 200 and body:
            os.makedirs(os.path.join(DATA, name), exist_ok=True)
            json.dump(body, open(os.path.join(DATA, name, "latest.json"), "w"))
            counts[name] = 1
        elif st not in (200, 204):
            errors[name] = f"HTTP {st}"
    total = sum(counts.values())
    if total == 0 and errors:
        return write_status("pull_failed", "; ".join(f"{k}: {v}" for k, v in list(errors.items())[:3]), counts=counts)
    return write_status("ok", f"Pulled {total} records for {start} – {end}.", counts=counts, errors=errors or None,
                        last_sync_day=end.isoformat())


if __name__ == "__main__":
    try:
        cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
        if cmd == "status":
            have_tok = os.path.exists(TOKEN) and time.time() < json.load(open(TOKEN)).get("expires_at", 0)
            has_key = bool(read_key())
            write_status("ready" if has_key else "no_key",
                         ("Key present; token " + ("valid." if have_tok else "will be fetched on next pull.")) if has_key
                         else "No Garmin key in GARMIN_API_KEY or the Keychain")
        elif cmd == "token":
            tok, err = get_token(force=True)
            write_status(*(err or ("ready", "Access token obtained (valid ~24 h).")))
        elif cmd == "pull":
            today = date.today()
            if "--since" in sys.argv:
                start = date.fromisoformat(sys.argv[sys.argv.index("--since") + 1])
            else:
                start = today - timedelta(days=int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 14)
            pull(start, today)
        else:
            print(__doc__)
    except Exception as e:
        write_status("error", f"{type(e).__name__}: {scrub(e)}")
        sys.exit(1)
