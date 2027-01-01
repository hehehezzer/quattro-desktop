#!/usr/bin/python3
"""Display-only Codex quotas from omp's supported usage API; no session control."""
from __future__ import annotations

import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time

HOME = Path.home()
CACHE = Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / "quattro/agents/usage/native-omp.json"
MAX_AGE_SECONDS = 900
PROVIDERS = ("openai-codex",)


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def normalize(payload, provider="openai-codex"):
    reports = [report for report in payload.get("reports", [])
               if isinstance(report, dict) and report.get("provider") == provider]
    # Never attribute an arbitrary pooled account to the legacy desktop selection.
    if len(reports) != 1:
        raise ValueError("ambiguous or unavailable native account")
    report = reports[0]
    fetched = report.get("fetchedAt")
    if not number(fetched) or fetched <= 0 or fetched > (time.time() + 60) * 1000:
        raise ValueError("invalid refresh time")
    windows = []
    for limit in report.get("limits", []):
        if not isinstance(limit, dict) or limit.get("id") not in (
            "openai-codex:primary", "openai-codex:secondary"
        ):
            continue
        scope = limit.get("scope") or {}
        if scope.get("model") or scope.get("provider", provider) != provider:
            continue
        amount = limit.get("amount") or {}
        window = limit.get("window") or {}
        fraction = amount.get("usedFraction")
        if not number(fraction):
            used, total = amount.get("used"), amount.get("limit")
            if not number(used) or not number(total) or total <= 0:
                continue
            fraction = used / total
        if not 0 <= fraction <= 1:
            continue
        duration = window.get("durationMs")
        if not number(duration) or duration <= 0:
            continue
        minutes = duration / 60000
        reset = window.get("resetsAt")
        windows.append({
            "usedPercent": round(fraction * 100, 1),
            "resetAt": reset / 1000 if number(reset) and reset > 0 else None,
            "windowMinutes": minutes,
            "label": {300: "5h", 1440: "D", 10080: "W"}.get(minutes, "Usage"),
        })
    if not windows:
        raise ValueError("no reported limit windows")
    windows.sort(key=lambda item: item["windowMinutes"])
    plan = (report.get("metadata") or {}).get("planType")
    if not isinstance(plan, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", plan):
        plan = None
    return {
        "schemaVersion": 1, "source": "omp", "provider": provider, "alias": "omp · Codex",
        "loggedIn": True, "authenticationRequired": False, "plan": plan,
        "primary": windows[0], "secondary": windows[1] if len(windows) > 1 else None,
        "lastSuccessfulRefresh": dt.datetime.fromtimestamp(fetched / 1000, dt.timezone.utc).isoformat(),
        "fetchedAt": fetched,
    }


def latest_login(provider="openai-codex"):
    """Read only login ordering metadata when omp retains several logins."""
    database = HOME / ".omp/agent/agent.db"
    if not database.is_file():
        return None
    connection = None
    try:
        connection = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=2)
        rows = connection.execute(
            "SELECT id, created_at, CASE WHEN json_valid(CAST(data AS TEXT)) "
            "THEN json_extract(CAST(data AS TEXT), '$.authorizedAt') END "
            "FROM auth_credentials WHERE provider = ? AND credential_type = 'oauth' "
            "AND disabled_cause IS NULL",
            (provider,),
        ).fetchall()
    except sqlite3.Error:
        return None
    finally:
        if connection is not None:
            connection.close()
    if len(rows) < 2:
        return None
    candidates = []
    for credential_id, created, authorized in rows:
        if not number(authorized):
            authorized = created * 1000 if number(created) else None
        if type(credential_id) is not int or not number(authorized):
            return None
        candidates.append((authorized, credential_id))
    authorized, credential_id = max(candidates)
    return credential_id, authorized


def select_latest(payload, provider, latest):
    if latest is None:
        return payload
    reports = payload.get("reports", [])
    if not isinstance(reports, list):
        raise ValueError("invalid usage reports")
    selected = []
    for report in reports:
        if isinstance(report, dict) and report.get("provider") == provider:
            metadata = report.get("metadata")
            if not isinstance(metadata, dict) or metadata.get("credentialId") != latest[0]:
                continue
        selected.append(report)
    result = dict(payload)
    result["reports"] = selected
    return result


def cache_path(provider):
    return CACHE if provider == "openai-codex" else CACHE.with_name(f"native-{provider}.json")


def publish(snapshot, provider="openai-codex"):
    destination = cache_path(provider)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".native-omp-", dir=destination.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(snapshot, stream, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def saved(provider="openai-codex"):
    try:
        data = cache_path(provider).read_bytes()
        if len(data) > 16384:
            return {}
        value = json.loads(data)
        return value if isinstance(value, dict) and value.get("source") == "omp" else {}
    except (OSError, ValueError):
        return {}


def display(snapshot, error=""):
    snapshot = dict(snapshot)
    fetched = snapshot.get("fetchedAt")
    stale = bool(error) or not number(fetched) or time.time() * 1000 - fetched > MAX_AGE_SECONDS * 1000
    if any(number(window.get("resetAt")) and window["resetAt"] < time.time()
           for window in (snapshot.get("primary"), snapshot.get("secondary")) if isinstance(window, dict)):
        stale = True
    has_limits = isinstance(snapshot.get("primary"), dict)
    snapshot.update({
        "schemaVersion": 1, "stale": stale,
        "status": "stale" if has_limits and stale else "live" if has_limits else "unavailable",
        "message": error or ("Showing saved native limits." if stale else "Native omp Codex limits"),
    })
    return snapshot


def main():
    snapshots = {provider: saved(provider) for provider in PROVIDERS}
    logins = {provider: latest_login(provider) for provider in PROVIDERS}
    errors = {}
    for provider, latest in logins.items():
        fetched = snapshots[provider].get("fetchedAt")
        # Do not show the previous account's saved quota after a new login.
        if latest is not None and (not number(fetched) or fetched < latest[1]):
            snapshots[provider] = {}
    try:
        search_path = str(HOME / ".local/bin") + os.pathsep + os.environ.get("PATH", os.defpath)
        command = shutil.which("omp", path=search_path)
        if command is None:
            raise FileNotFoundError("omp")
        args = [command, "usage", "--json", "--redact", "--no-extensions"]
        extension = HOME / ".omp/agent/extensions/codex-accounts.ts"
        if extension.is_file():
            args.extend(["--extension", str(extension)])
        result = subprocess.run(
            args, cwd=HOME, env={"HOME": str(HOME), "PATH": search_path, "LANG": "C.UTF-8"},
            capture_output=True, timeout=35, check=True,
        )
        if len(result.stdout) > 1048576:
            raise ValueError("oversized quota response")
        payload = json.loads(result.stdout)
        for provider in PROVIDERS:
            try:
                fresh = normalize(select_latest(payload, provider, logins[provider]), provider)
                publish(fresh, provider)
                snapshots[provider] = fresh
            except (OSError, ValueError, TypeError, AttributeError):
                errors[provider] = "Limits unavailable. Check omp /usage or this account's login."
    except subprocess.TimeoutExpired:
        errors = dict.fromkeys(PROVIDERS, "Native usage refresh timed out.")
    except (OSError, ValueError, TypeError, AttributeError, subprocess.CalledProcessError):
        # Raw provider output and credential/account metadata never reach QML or disk.
        errors = dict.fromkeys(PROVIDERS, "Native Codex limits unavailable. Check omp /usage.")
    accounts = []
    for index, provider in enumerate(PROVIDERS, 1):
        account = display(snapshots[provider], errors.get(provider, ""))
        account.update({"provider": provider, "alias": f"Account {index}"})
        accounts.append(account)
    snapshot = display(snapshots[PROVIDERS[0]], errors.get(PROVIDERS[0], ""))
    snapshot["accounts"] = accounts
    print(json.dumps(snapshot, allow_nan=False))


if __name__ == "__main__":
    main()
