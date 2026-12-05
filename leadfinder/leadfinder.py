"""Lead finder helper for Nod: collect, filter and de-duplicate client project posts.

Nod runs this in its workspace on every scheduled run (see SCHEDULE.md and PLAYBOOK.md).
Python standard library only. Every changeable value comes from config.json; the fingerprint length is a
key-format constant here, because changing it would invalidate every stored text key.

Commands (all print one JSON object on stdout):
  collect   fetch the free sources, filter, drop leads already sent, write candidates.json
  add       add posts Nod found in its browser (JSON file) to candidates.json, same filters
  select    pick the leads to send from the ones Nod judged qualified (smallest window with >= min)
            and write the ready-to-send report to state/report.txt
  mark-sent remember the sent leads so they never repeat
  status    counts and dates, for troubleshooting

Exit codes: 0 ok, 2 bad input, 3 damaged state file (kept aside, nothing reset), 4 another run holds the lock.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import hashlib
import html
import http.client
import json
import math
import os
import re
import socket
import statistics
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, cast

if sys.platform != "win32":
    import fcntl

HERE = Path(__file__).resolve().parent
STATE_VERSION = 1
# Query parameters that only track visitors; removed so the same post always has the same link.
TRACKING_PARAMS = re.compile(
    r"^(utm_.*|ref|ref_src|refsrc|fbclid|gclid|trk|trackingid|si|igshid|mc_cid|mc_eid|mibextid|rcm|_rdr|sfnsn"
    r"|__cft__.*|__tn__|__xts__.*)$", re.IGNORECASE)
# Plausible posting times (2000-01-01 to 2100-01-01); anything outside is treated as unknown.
MIN_TS, MAX_TS = 946_684_800.0, 4_102_444_800.0
# Posts dated more than this far in the future are rejected (clock skew allowance).
FUTURE_SLACK_SECONDS = 3600
# Report text is posted to Slack as written: these would become mass mentions.
SLACK_MENTION = re.compile(r"@(channel|here|everyone)\b", re.IGNORECASE)
REPORTED_FILES = ("leadfinder.py", "config.json", "PLAYBOOK.md")
SCORE_MIN, SCORE_MAX = 1, 10


class InputError(Exception):
    """Bad command input or configuration (exit 2)."""


class StateError(Exception):
    """The saved state file is damaged (exit 3)."""


class BusyError(Exception):
    """Another lead-finder command is changing the state files (exit 4)."""


# ---------------------------------------------------------------- configuration

# Every number the code reads from config.json, so a missing or mistyped value is a clear config error (exit 2).
REQUIRED_NUMBERS = (
    "http.timeout_seconds", "http.max_response_bytes", "http.max_redirects", "http.request_deadline_seconds",
    "http.delay_between_requests_seconds", "http.collect_deadline_seconds", "lock.wait_seconds", "lock.stale_seconds",
    "lock.run_stale_seconds", "text_key_retention_days",
    "browser.max_pages_per_site", "browser.max_scroll_screens", "browser.searches_per_site",
    "browser.niche_queries_per_run", "browser.runs_per_day", "browser.max_social_scroll_screens",
    "browser.scroll_until_hours", "browser.wide_scroll_until_hours", "browser.page_load_wait_seconds",
    "browser.time_budget_minutes",
    "min_leads", "max_leads", "max_candidates",
    "max_candidates_per_source", "max_text_chars", "retention_days", "budget.floor_usd_per_hour", "budget.fixed_min_usd",
    "scoring.clear_scope_max", "scoring.budget_max", "scoring.fresh_bonus", "scoring.fresh_hours",
    "competition.quiet_max_bids", "competition.busy_min_bids", "competition.quiet_bonus", "competition.busy_penalty",
    "rotation.utc_hour_from", "trends.window_days", "trends.keep_days", "trends.bid_keep_days", "trends.max_bid_posts",
    "trends.min_bid_samples", "reach.max_comments",
)
NICHE_KEY = re.compile(r"^[a-z0-9-]{1,30}$")
# Budget types and how the report names them. Pay per period is turned into an hourly rate with
# budget.hours_per_period from config.json.
PERIOD_TYPES = ("daily", "weekly", "monthly", "yearly")
BUDGET_UNITS = {"hourly": "per hour", "fixed": "fixed", "daily": "per day", "weekly": "per week",
                "monthly": "per month", "yearly": "per year"}
CURRENCY_CODE = re.compile(r"[A-Za-z]{3}")  # used with fullmatch, so "USD\n" is refused
MAX_AMOUNT = 1e12  # larger amounts are garbled text, and huge integers would overflow float maths
HOURS_IN_WEEK = 168  # a stated weekly hour count above this is a misreading
BUDGET_DESCRIPTION_KEYS = ("type", "currency", "full_time", "hours_per_week")  # every other key carries pay


def _texts(value: Any, *, allow_empty: bool = False) -> bool:
    return (isinstance(value, list) and (allow_empty or bool(value))
            and all(isinstance(v, str) and v.strip() for v in value))


def load_niches(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The owner's niches: words that tag a post, extra searches for the daily deep search, and a count query."""
    niches = cfg.get("niches")
    if not isinstance(niches, list) or not niches:
        raise InputError("niches must be a non-empty list")
    out, keys = [], set()
    for n in niches:
        if (not isinstance(n, dict) or not isinstance(n.get("key"), str) or not NICHE_KEY.match(n["key"])
                or n["key"] in keys or not isinstance(n.get("name"), str) or not n["name"].strip()
                or not _texts(n.get("match")) or not _texts(n.get("deep_queries"))
                or not _texts(n.get("browser_queries")) or not isinstance(n.get("count_query"), str)
                or not n["count_query"].strip()):
            raise InputError("each niche needs a unique key (a-z, 0-9, -), a name, match, deep_queries and "
                             "browser_queries lists and a count_query")
        keys.add(n["key"])
        out.append({**n, "_re": whole_words(n["match"])})
    return out


def whole_words(patterns: list[str]) -> re.Pattern[str]:
    """Match any pattern only as whole words (case-insensitive): "react" does not match "reactive"."""
    try:
        return re.compile(r"(?<![a-z0-9])(?:" + "|".join(f"(?:{p})" for p in patterns) + r")(?![a-z0-9])", re.IGNORECASE)
    except (re.error, TypeError) as exc:
        raise InputError(f"bad keyword pattern: {exc}") from exc


def _number(cfg: dict[str, Any], dotted: str) -> float:
    value: Any = cfg
    for part in dotted.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise InputError(f"config value {dotted} must be a number of 0 or more")
    return float(value)


def load_config(path: Path) -> dict[str, Any]:
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, RecursionError) as exc:
        raise InputError(f"cannot read config {path.name}: {exc}") from exc
    if not isinstance(cfg, dict):
        raise InputError("config must be a JSON object")
    for dotted in REQUIRED_NUMBERS:
        _number(cfg, dotted)
    windows = cfg.get("windows_hours")
    if (not isinstance(windows, list) or not windows or not all(type(w) is int for w in windows)
            or windows != sorted(set(windows)) or windows[0] <= 0):
        raise InputError("windows_hours must be a non-empty ascending list of positive whole hours")
    if not 1 <= cfg["min_leads"] <= cfg["max_leads"]:
        raise InputError("need 1 <= min_leads <= max_leads")
    if cfg["retention_days"] * 24 <= windows[-1]:
        raise InputError("retention_days must be longer than the largest window, or old leads could repeat")
    if cfg["text_key_retention_days"] * 24 <= windows[-1] or cfg["text_key_retention_days"] > cfg["retention_days"]:
        raise InputError("text_key_retention_days must be longer than the largest window and at most retention_days")
    deadline = cfg["http"]["collect_deadline_seconds"]
    if cfg["lock"]["stale_seconds"] <= deadline or cfg["lock"]["run_stale_seconds"] <= deadline:
        raise InputError("lock.stale_seconds and lock.run_stale_seconds must be longer than http.collect_deadline_seconds")
    rates = cfg["budget"].get("fx_to_usd")
    if not isinstance(rates, dict) or "USD" not in rates:
        raise InputError("budget.fx_to_usd must map currency codes to rates and include USD")
    for code, rate in rates.items():
        if not code.startswith("_") and (isinstance(rate, bool) or not isinstance(rate, (int, float))
                                         or not math.isfinite(rate) or rate <= 0):
            raise InputError(f"budget.fx_to_usd.{code} must be a positive number")
    hours = cfg["budget"].get("hours_per_period")
    if (not isinstance(hours, dict) or {k for k in hours if not k.startswith("_")} != set(PERIOD_TYPES)
            or any(isinstance(hours[p], bool) or not isinstance(hours[p], (int, float)) or not math.isfinite(hours[p])
                   or hours[p] <= 0 for p in PERIOD_TYPES)):
        raise InputError(f"budget.hours_per_period must give positive hours for {', '.join(PERIOD_TYPES)}")
    scoring = cfg["scoring"]
    fit = scoring.get("service_fit")
    if not isinstance(fit, dict) or not fit or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in fit.values()):
        raise InputError("scoring.service_fit must map service groups to points")
    top = max(fit.values()) + scoring["clear_scope_max"] + scoring["budget_max"] + scoring["fresh_bonus"]
    if top != SCORE_MAX:
        raise InputError(f"scoring maximums add up to {top:g}, not the score maximum {SCORE_MAX}")
    keywords = cfg.get("keywords")
    if not isinstance(keywords, dict):
        raise InputError("config needs a keywords object")
    for name in ("drop", "service", "offer", "unpaid_terms", "avoid_topics", "full_time", "full_time_exceptions", "closed_title",
                 "filled", "outside_stack", "staffing"):
        patterns = keywords.get(name)
        if not isinstance(patterns, list) or not patterns:
            raise InputError(f"keywords.{name} must be a non-empty list of patterns")
        cfg[f"_{name}_re"] = whole_words(patterns)
    try:  # closed_title patterns carry their own anchors and brackets ("[Filled]", "... - closed"), so no word edges
        cfg["_closed_title_re"] = re.compile("|".join(f"(?:{p})" for p in keywords["closed_title"]), re.IGNORECASE)
    except (re.error, TypeError) as exc:
        raise InputError(f"bad keyword pattern: {exc}") from exc
    try:  # a tag counts only where advertisers put it: at the start of the title ("[For Hire]React dev" too)
        cfg["_drop_re"] = re.compile(r"^\s*(?:" + "|".join(f"(?:{p})" for p in keywords["drop"]) + ")", re.IGNORECASE)
    except re.error as exc:
        raise InputError(f"bad keyword pattern: {exc}") from exc
    if not isinstance(cfg.get("sources"), dict) or not isinstance(cfg.get("user_agent"), str):
        raise InputError("config needs sources and user_agent")
    cfg["_niches"] = load_niches(cfg)
    if cfg["rotation"]["utc_hour_from"] > 23 or not isinstance(cfg["rotation"].get("enabled"), bool):
        raise InputError("rotation needs enabled (true or false) and utc_hour_from between 0 and 23")
    if cfg["competition"]["quiet_max_bids"] >= cfg["competition"]["busy_min_bids"]:
        raise InputError("competition.quiet_max_bids must be below competition.busy_min_bids")
    trends = cfg["trends"]
    if not isinstance(trends.get("enabled"), bool) or not 1 <= trends["window_days"] <= trends["bid_keep_days"]:
        raise InputError("trends needs enabled (true or false) and 1 <= window_days <= bid_keep_days")
    if any(type(trends[k]) is not int for k in ("window_days", "keep_days", "bid_keep_days", "max_bid_posts")):
        raise InputError("trends window_days, keep_days, bid_keep_days and max_bid_posts must be whole numbers")
    if trends["enabled"] and not cfg["rotation"]["enabled"]:
        raise InputError("trends are counted on the daily deep-search run: enable rotation or disable trends")
    if cfg["trends"]["keep_days"] < 2 * cfg["trends"]["window_days"]:
        raise InputError("trends.keep_days must be at least twice window_days, to compare with the week before")
    check_browser(cfg["browser"], cfg["_niches"])
    if type(cfg["reach"]["max_comments"]) is not int or cfg["reach"]["max_comments"] < 0:
        raise InputError("reach.max_comments must be a whole number of 0 or more")
    proof = cfg.get("proof_by_niche")
    keys = {n["key"] for n in cfg["_niches"]}
    if (not isinstance(proof, dict)
            or any(not k.startswith("_") and (k not in keys or not isinstance(v, str) or len(v) > 200)
                   for k, v in proof.items())):
        raise InputError("proof_by_niche must map niche keys to texts of at most 200 characters")
    return cfg


def _seconds_range(value: Any) -> bool:
    return (isinstance(value, list) and len(value) == 2
            and all(not isinstance(p, bool) and isinstance(p, (int, float)) and math.isfinite(p) for p in value)
            and 0 <= value[0] <= value[1])


MAX_BROWSER_MINUTES = 22  # Nod stops a turn after 30 minutes; collect, judging, select and delivery take the rest


def check_browser(b: dict[str, Any], niches: list[dict[str, Any]]) -> None:
    """The social-site search plan settings (see browser_plan)."""
    whole = ("searches_per_site", "niche_queries_per_run", "runs_per_day", "max_social_scroll_screens",
             "scroll_until_hours", "wide_scroll_until_hours")
    if any(type(b[k]) is not int or b[k] < 1 for k in whole) or b["runs_per_day"] > 24:
        raise InputError(f"browser {', '.join(whole)} must be whole numbers of 1 or more (runs_per_day at most 24)")
    if not 1 <= b["time_budget_minutes"] <= MAX_BROWSER_MINUTES:
        raise InputError(f"browser.time_budget_minutes must be 1 to {MAX_BROWSER_MINUTES}: a Nod turn is stopped "
                         "after 30 minutes, and judging and delivery need the rest")
    if b["wide_scroll_until_hours"] < b["scroll_until_hours"]:
        raise InputError("browser.wide_scroll_until_hours must be at least scroll_until_hours")
    for name in ("pause_seconds", "scroll_wait_seconds"):
        if not _seconds_range(b.get(name)):
            raise InputError(f"browser.{name} must be [shortest, longest] seconds with 0 <= shortest <= longest")
    if not _texts(b.get("general_queries")):
        raise InputError("browser.general_queries must be a non-empty list of searches")
    sites = b.get("social_sites")
    if not isinstance(sites, list):
        raise InputError("browser.social_sites must be a list")
    names = set()
    for s in sites:
        if (not isinstance(s, dict) or not isinstance(s.get("name"), str) or not s["name"].strip()
                or s["name"] in names or not isinstance(s.get("exact_phrases"), bool)
                or any(not isinstance(s.get(k), str) or "{query}" not in s[k] or not valid_https_url(s[k])
                       for k in ("url", "wide_url"))):
            raise InputError("each browser.social_sites entry needs a unique name, https url and wide_url "
                             "containing {query}, and exact_phrases true or false")
        names.add(s["name"])
    queries = list(b["general_queries"]) + [q for n in niches for q in n["browser_queries"]]
    bad = [q for q in queries if not valid_query(q)]
    if bad:
        raise InputError("browser queries need words, straight quotes in pairs around words, and no "
                         f"AND, OR, NOT or brackets (Facebook does not understand them): {bad[:3]}")
    runs = int(b["runs_per_day"])
    busiest = max(sum(min(len(n["browser_queries"]), int(b["niche_queries_per_run"]))
                      for i, n in enumerate(niches) if i % runs == slot) for slot in range(runs))
    if len(b["general_queries"]) + busiest > b["searches_per_site"]:
        raise InputError(f"browser.searches_per_site ({b['searches_per_site']}) is below the "
                         f"{len(b['general_queries'])} general searches plus {busiest} niche searches of the busiest "
                         "run: raise it, or a niche would silently lose its searches")


# ---------------------------------------------------------------- network


class HttpClient:
    """HTTPS GET with timeout, size cap, redirect limit, a polite delay per host and a hard time limit.

    The time limit covers the whole request: name lookup, connect, TLS, redirects, headers and body. The
    fetch runs in a worker thread and the caller waits only until the limit, so this holds on every
    platform whatever the server does; the abandoned socket is then shut down and closed.
    `stop_at` (time.monotonic seconds) is an extra limit for the whole collect, set by cmd_collect.
    """

    def __init__(self, cfg: dict[str, Any], sleep: Callable[[float], None] = time.sleep):
        h = cfg["http"]
        self.timeout = h["timeout_seconds"]
        self.deadline = h["request_deadline_seconds"]
        self.max_bytes = h["max_response_bytes"]
        self.max_redirects = h["max_redirects"]
        self.delay = h["delay_between_requests_seconds"]
        self.user_agent = cfg["user_agent"]
        self.sleep = sleep
        self.stop_at: float | None = None
        self._last: dict[str, float] = {}

    def _left(self, stop: float) -> float:
        left = stop - time.monotonic()
        if left <= 0:
            raise TimeoutError(f"request took longer than {self.deadline} s or the collect time limit")
        return float(min(self.timeout, left))

    def get(self, url: str, params: dict[str, Any] | None = None) -> bytes:
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
        stop = time.monotonic() + self.deadline
        if self.stop_at is not None:
            stop = min(stop, self.stop_at)
        self._left(stop)
        outcome: dict[str, Any] = {}
        sockets: list[Any] = []
        cancelled = threading.Event()

        def work() -> None:
            try:
                outcome["body"] = self._fetch(url, stop, sockets, cancelled)
            except SOURCE_ERRORS as exc:  # handed to the caller below, which raises it
                outcome["error"] = exc
            except BaseException as exc:  # a bug: the caller raises it unchanged
                outcome["bug"] = exc
                raise

        worker = threading.Thread(target=work, name=f"leadfinder-http-{id(self)}", daemon=True)
        worker.start()
        worker.join(max(0.0, stop - time.monotonic()))
        if worker.is_alive():
            cancelled.set()  # the worker stops at its next step; its socket is closed here or by itself
            # Release the abandoned connection. shutdown() acts on the connection itself: it wakes a read blocked
            # in the worker on Linux and works even while http.client still holds the socket, where close() alone
            # only drops this reference.
            for sock in list(sockets):
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
                with contextlib.suppress(OSError):
                    sock.close()
            raise TimeoutError(f"request took longer than {self.deadline} s or the collect time limit")
        if isinstance(outcome.get("error"), TimeoutError):  # a socket timeout set from the same limit
            raise TimeoutError(f"request took longer than {self.deadline} s or the collect time limit") from outcome["error"]
        if "error" in outcome:
            raise outcome["error"]
        if "bug" in outcome:
            raise outcome["bug"]
        return bytes(outcome["body"])

    def _fetch(self, url: str, stop: float, sockets: list[Any], cancelled: threading.Event) -> bytes:
        first_host = urllib.parse.urlsplit(url).hostname
        for _ in range(self.max_redirects + 1):
            parts = urllib.parse.urlsplit(url)
            if parts.scheme != "https" or not parts.hostname:
                raise ValueError(f"refusing non-HTTPS URL {url!r}")
            if parts.hostname != first_host:
                raise ValueError(f"refusing redirect to another host ({parts.hostname})")
            wait = self._last.get(parts.hostname, 0) + self.delay - time.monotonic()
            if wait > 0:
                self.sleep(min(wait, self._left(stop)))
            conn = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=self._left(stop))
            try:
                conn.connect()
                if conn.sock is not None:  # kept: http.client drops conn.sock after a "Connection: close" response
                    sockets.append(conn.sock)
                if cancelled.is_set():  # the caller gave up while this connection was being made
                    raise TimeoutError("request abandoned after the time limit")
                path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
                conn.request("GET", path, headers={"User-Agent": self.user_agent, "Accept": "*/*"})
                resp = conn.getresponse()
                self._last[parts.hostname] = time.monotonic()
                if resp.status in (301, 302, 303, 307, 308) and resp.getheader("Location"):
                    url = urllib.parse.urljoin(url, resp.getheader("Location"))
                    continue
                body = self._read_body(resp, stop, cancelled)
            finally:
                conn.close()
            if len(body) > self.max_bytes:
                raise ValueError(f"response larger than {self.max_bytes} bytes")
            if resp.status != 200:
                raise ValueError(f"HTTP {resp.status}")
            return body
        raise ValueError("too many redirects")

    def _read_body(self, resp: http.client.HTTPResponse, stop: float, cancelled: threading.Event) -> bytes:
        """Read up to max_bytes + 1 in single-receive chunks; a body cut short of its stated length is an error."""
        chunks, size = [], 0
        while size <= self.max_bytes:
            if cancelled.is_set():
                raise TimeoutError("request abandoned after the time limit")
            self._left(stop)
            chunk = resp.read1(min(65536, self.max_bytes + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        if size <= self.max_bytes and getattr(resp, "length", None):
            raise ValueError("response ended before its stated length")
        return b"".join(chunks)


# ---------------------------------------------------------------- helpers


def now_ts() -> float:
    return time.time()


def to_ts(value: Any) -> float | None:
    """Unix seconds (or ms), ISO 8601 or RFC 822 date to Unix seconds; None if unknown."""
    if value in (None, "") or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            ts = float(value) / 1000 if value > 1e12 else float(value)
        except OverflowError:  # integers with hundreds of digits
            return None
        return ts if MIN_TS <= ts <= MAX_TS else None
    text = str(value).strip()
    if text.isascii() and text.isdigit():  # "²".isdigit() is True but int("²") fails
        return to_ts(int(text)) if len(text) <= 16 else None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    try:
        ts = parsed.timestamp()
    except (OverflowError, OSError, ValueError):
        return None
    return ts if MIN_TS <= ts <= MAX_TS else None


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_text(raw: str, limit: int) -> str:
    """Plain text from HTML: entities are decoded first, so encoded tags are removed as well.

    Only the first limit * 10 characters are read, so a huge field costs no more than a normal one.
    """
    text = html.unescape((raw or "")[: limit * 10])
    text = re.sub(r"<(br|p|/p|li|div)[^<>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^<>]*>", " ", text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:limit]


def valid_https_url(url: Any) -> bool:
    """One printable HTTPS link with a host and no user part: nothing that could add lines or hide the real host."""
    if not isinstance(url, str) or not url.isprintable() or " " in url or len(url) > 2000:
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        return parts.scheme == "https" and bool(parts.hostname) and "@" not in parts.netloc
    except ValueError:
        return False


def canonical_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    host = host.removeprefix("www.")
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True) if not TRACKING_PARAMS.match(k)]
    path = parts.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit(("https", host, path, urllib.parse.urlencode(sorted(query)), ""))


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


# First words of the body: copies on other sites start the same but are often cut shorter, so the whole body
# cannot be used. Accepted trade-off: two different posts with the same 20-word opening count as one lead.
FINGERPRINT_WORDS = 20
FINGERPRINT_MIN_WORDS = 12  # shorter bodies are too generic to identify a post
# A post saved with its poster's page (no post link) is also known by that page plus its first 12 words: Nod copies
# the same post with more or less text from run to run ("See more" opened or not), which changes its id. Twelve
# words, not fewer: a company page opens many posts the same way ("We're hiring! Looking for a freelance
# developer to build ..."), and those should stay separate. Accepted trade-off (review, 5 December 2026): two
# different posts from one page whose first 12 words are identical count as one post; the key is forgotten soon
# after the largest window (cmd_mark_sent), because a re-copy can only turn up while the post can be collected.
POSTER_KEY_WORDS = 12
POSTER_KEY_MIN_WORDS = 12
POSTER_KEY_MARGIN_HOURS = 48  # posting times are copied from "3d ago", so allow for that rounding


def fingerprint(text: str) -> str | None:
    """Body-only fingerprint: titles differ between sites (and Nod writes some of them), bodies do not."""
    words = re.sub(r"[^a-z0-9]+", " ", text.lower()).split()
    return " ".join(words[:FINGERPRINT_WORDS]) if len(words) >= FINGERPRINT_MIN_WORDS else None


def lead_keys(item: dict[str, Any]) -> list[str]:
    """Every key that identifies this lead: source id, cleaned link and body fingerprint."""
    keys = [item["id"]]
    if not item.get("poster_link"):  # a poster's page is shared by all their posts, so it identifies none of them
        keys.append("url:" + digest(canonical_url(item["url"])))
    else:
        opening = (poster_words(item["text"]) or poster_words(item["title"])).split()[:POSTER_KEY_WORDS]
        if len(opening) >= POSTER_KEY_MIN_WORDS:
            keys.append("poster:" + digest(canonical_url(item["url"]) + "\n" + " ".join(opening)))
    fp = fingerprint(item["text"])
    if fp:
        keys.append("txt:" + digest(fp))
    return keys


def budget_usd(cfg: dict[str, Any], amount: float | None, currency: str | None) -> float | None:
    if amount is None or not currency:
        return None
    rate = cfg["budget"]["fx_to_usd"].get(currency.upper())
    return round(amount * rate, 2) if isinstance(rate, (int, float)) else None


def make_item(cfg: dict[str, Any], *, source: str, native_id: str, url: str, title: str, text: str,
              posted: Any, budget: dict[str, Any] | None = None) -> dict[str, Any]:
    ts = to_ts(posted)
    item = {
        "id": f"{source}:{native_id}",
        "source": source,
        "url": url,
        "title": clean_text(title, 300),
        "text": clean_text(text, cfg["max_text_chars"]),
        "posted_at": iso(ts) if ts else None,
        "budget": budget,
    }
    return item


def freelancer_budget(cfg: dict[str, Any], project: dict[str, Any]) -> dict[str, Any]:
    currency = (project.get("currency") or {}).get("code")
    raw = project.get("budget") or {}
    low, high = raw.get("minimum"), raw.get("maximum")
    return {
        "type": project.get("type"),  # "fixed" or "hourly"
        "min": low, "max": high, "currency": currency,
        "max_usd": budget_usd(cfg, high if high is not None else low, currency),
    }


def _amount(value: Any) -> bool:
    """A usable money amount or hour count: a real number above 0 and below MAX_AMOUNT."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, int):
        return 0 < value < MAX_AMOUNT
    return math.isfinite(value) and 0 < value < MAX_AMOUNT


def _names_pay(raw: Any) -> bool:
    """Whether a browser post's budget value names an amount at all: {}, "", false, 0, "not stated" and
    "DM for rate" name none, so they count as no budget rather than as pay that could not be read. An object
    with anything besides its type, currency and hour fields (an "amount" or "salary" key) names pay, so a
    misplaced amount is reported as unreadable instead of disappearing."""
    if isinstance(raw, dict):
        return any(v not in (None, "", [], {}) for k, v in raw.items() if k not in BUDGET_DESCRIPTION_KEYS)
    if isinstance(raw, str):
        return any(ch.isdigit() for ch in raw)
    return bool(raw) and not isinstance(raw, bool)


def says_full_time(raw: Any) -> bool:
    """True when a browser post's budget marks the work full-time, however the flag is written (true, 1, "true",
    "yes") and whatever else in the budget is unusable: the owner takes no full-time roles."""
    if not isinstance(raw, dict):
        return False
    flag = raw.get("full_time")
    if isinstance(flag, str):
        return flag.strip().lower() in ("true", "yes", "y", "1", "full-time", "full time")
    return flag is True or (type(flag) is int and flag == 1)


def browser_budget(cfg: dict[str, Any], raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    """A browser post's stated pay as (budget, None), (None, None) when it names none, or (None, why) when unusable.

    A budget that marks the work full-time is dropped as a job before this matters (says_full_time, owner
    feedback 1 December 2026). Pay per day, week, month or year gets the working `hours` of that period, used to
    check the hourly floor: the post's own hours a week scaled to the period (budget.hours_per_period); otherwise
    None and the floor is not applied, because a part-time monthly retainer would look far too cheap at full-time
    hours. hours_per_week and full_time are read only for pay per period, so a stray value never spoils an hourly
    or fixed budget."""
    if not _names_pay(raw):
        return None, None
    if not isinstance(raw, dict):
        return None, "must be an object"
    kind = raw.get("type")
    kind = kind.strip().lower() if isinstance(kind, str) else None
    if kind not in BUDGET_UNITS:
        return None, f"type must be one of {', '.join(BUDGET_UNITS)}"
    currency = raw.get("currency")
    if not isinstance(currency, str) or not CURRENCY_CODE.fullmatch(currency):
        return None, "currency must be a three-letter code such as USD"
    low, high = raw.get("min"), raw.get("max")
    if any(v is not None and not _amount(v) for v in (low, high)):
        return None, "min and max must be numbers above 0 (leave the budget out when no amount is given)"
    if low is None and high is None:
        return None, "put the amount in min or max"
    if low is not None and high is not None and low > high:
        return None, "min is above max"
    hours = None
    if kind in PERIOD_TYPES:
        full = cfg["budget"]["hours_per_period"]
        weekly, full_time = raw.get("hours_per_week"), raw.get("full_time", False)
        if not isinstance(full_time, bool):
            return None, "full_time must be true or false"
        if weekly is not None and not (_amount(weekly) and weekly <= HOURS_IN_WEEK):
            return None, f"hours_per_week must be a number above 0 and at most {HOURS_IN_WEEK}"
        if weekly is not None:  # pay marked full_time is dropped in drop_reason, so its hours never matter
            hours = weekly * full[kind] / full["weekly"]  # same share of the period as full-time hours
    code = currency.upper()
    return {"type": kind, "min": low, "max": high, "currency": code, "hours": hours,
            "max_usd": budget_usd(cfg, high if high is not None else low, code)}, None


def bid_count(project: dict[str, Any]) -> int | None:
    """Bids a Freelancer project has so far, or None when the API did not say."""
    stats = project.get("bid_stats")
    count = stats.get("bid_count") if isinstance(stats, dict) else None
    return count if type(count) is int and 0 <= count < 1_000_000 else None


def competition(cfg: dict[str, Any], bids: Any) -> str:
    """quiet, normal or busy by the number of bids so far; unknown for sources that do not show bids."""
    if type(bids) is not int:
        return "unknown"
    c = cfg["competition"]
    return "quiet" if bids <= c["quiet_max_bids"] else "busy" if bids >= c["busy_min_bids"] else "normal"


# ---------------------------------------------------------------- source adapters


# What a broken, blocked or changed source can raise; anything else is a bug and should surface.
SOURCE_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError,
                 http.client.HTTPException)
# Marker for one post a source sent in an unexpected shape: counted, and the rest of the source still used.
BAD_ITEM: dict[str, Any] = {"_bad": True}


def each(rows: Any, build: Callable[[Any], dict[str, Any] | None]) -> list[dict[str, Any]]:
    """Build one item per row; a malformed row becomes BAD_ITEM instead of failing the whole source."""
    out = []
    for row in rows:
        try:
            item = build(row)
        except SOURCE_ERRORS:
            out.append(BAD_ITEM)
            continue
        if item is not None:
            out.append(item)
    return out


Part = tuple[str, Callable[[], list[dict[str, Any]]]]


def gather(parts: list[Part]) -> list[dict[str, Any]]:
    """Fetch each part of a source (forum, feed, query) on its own: a failing part is reported by name and the
    other parts' posts are kept. Only when every part fails does the whole source fail."""
    items: list[dict[str, Any]] = []
    errors: list[tuple[str, BaseException]] = []
    for name, fetch in parts:
        try:
            items += fetch()
        except SOURCE_ERRORS as exc:
            errors.append((name, exc))
    if errors and len(errors) == len(parts):
        raise errors[0][1]
    return items + [{"_part_error": f"{name}: {type(exc).__name__}: {exc}"[:200]} for name, exc in errors]


def src_freelancer(client: HttpClient, cfg: dict[str, Any], since: float) -> list[dict[str, Any]]:
    s = cfg["sources"]["freelancer"]

    def build(p: dict[str, Any]) -> dict[str, Any]:
        item = make_item(cfg, source="freelancer", native_id=str(p["id"]), url=s["project_url_base"] + p["seo_url"],
                         title=p["title"], text=p.get("preview_description", ""), posted=p.get("time_submitted"),
                         budget=freelancer_budget(cfg, p))
        item["bids"] = bid_count(p)
        return item

    def fetch(query: str) -> list[dict[str, Any]]:
        data = json.loads(client.get(s["endpoint"], {"query": query, "limit": s["limit_per_query"],
                                                     "from_time": int(since), "compact": "true"}))
        return each(data["result"]["projects"], build)

    rotation = cfg.get("_rotation")  # the niche of today's deep search, set by collect once a day
    queries = list(dict.fromkeys(s["queries"] + (rotation["deep_queries"] if rotation else [])))
    found: dict[str, dict[str, Any]] = {}
    other = []
    for item in gather([(f"query {q!r}", functools.partial(fetch, q)) for q in queries]):
        if item is BAD_ITEM or "_part_error" in item:
            other.append(item)
        else:
            found[item["id"]] = item  # the same project found by several queries counts once
    return list(found.values()) + other


def src_discourse(client: HttpClient, cfg: dict[str, Any], since: float) -> list[dict[str, Any]]:
    parts: list[Part] = []
    for forum in cfg["sources"]["discourse"]["forums"]:
        source = "forum-" + re.sub(r"[^a-z0-9]+", "-", forum["name"].lower()).strip("-")

        def build(t: dict[str, Any], forum: dict[str, Any] = forum, source: str = source) -> dict[str, Any] | None:
            if t.get("pinned") or t.get("pinned_globally") or t.get("archived"):
                return None  # category guidelines; "closed" is kept: some forums close job posts at once and use DMs
            item = make_item(cfg, source=source, native_id=str(t["id"]), url=f"{forum['base']}/t/{t['slug']}/{t['id']}",
                             title=t["title"], text=t.get("excerpt", ""), posted=t.get("created_at"))
            posts = t.get("posts_count")
            if type(posts) is int and posts >= 1:
                item["comments"] = posts - 1  # replies under the job post: freelancers who answered already
            return item

        def fetch(url: str, build: Callable[[Any], dict[str, Any] | None]) -> list[dict[str, Any]]:
            return each(json.loads(client.get(url))["topic_list"]["topics"], build)

        parts.append((str(forum["name"]), functools.partial(fetch, forum["url"], build)))
    return gather(parts)


def src_hackernews(client: HttpClient, cfg: dict[str, Any], since: float) -> list[dict[str, Any]]:
    s = cfg["sources"]["hackernews"]

    def build(h: dict[str, Any]) -> dict[str, Any] | None:
        text = clean_text(h.get("comment_text") or "", cfg["max_text_chars"])
        if not text.upper().startswith(s["must_start_with"]):
            return None  # replies and "SEEKING WORK" posts
        return make_item(cfg, source="hackernews", native_id=str(h["objectID"]), url=s["item_url_base"] + str(h["objectID"]),
                         title=text.split("\n", 1)[0][:200], text=text, posted=h.get("created_at_i"))

    data = json.loads(client.get(s["endpoint"], {"query": s["query"], "tags": "comment", "hitsPerPage": s["hits"],
                                                 "numericFilters": f"created_at_i>{int(since)}"}))
    return each(data["hits"], build)


NO_TAG, NO_MORE_TAGS = -1, -2


def _tag_end(low: str, start: int, name: str) -> int:
    """Index just after `<name ...>` at start; NO_TAG for a longer name, NO_MORE_TAGS when no ">" follows."""
    after = start + 1 + len(name)
    if not low.startswith("<" + name, start) or (after < len(low) and low[after] not in " \t\r\n>/"):
        return NO_TAG
    gt = low.find(">", after)
    return gt + 1 if gt != -1 else NO_MORE_TAGS


def _rss_field(block: str, names: Iterable[str]) -> str:
    """Text of the first named element; plain string searches, so the time grows linearly with the feed."""
    low = block.lower()
    for name in (n.lower() for n in names):
        pos = 0
        while (start := low.find("<" + name, pos)) != -1:
            body = _tag_end(low, start, name)
            if body == NO_MORE_TAGS:
                break  # no ">" anywhere after this point, so no later tag can be complete either
            if body == NO_TAG:
                pos = start + 1
                continue
            close = low.find(f"</{name}>", body)
            if close == -1:
                break
            return re.sub(r"<!\[CDATA\[|\]\]>", "", block[body:close]).strip()
    return ""


def _atom_href(block: str) -> str:
    low = block.lower()
    start = low.find("<link")
    end = low.find(">", start) if start != -1 else -1
    m = re.search(r"href=\"([^\"]+)\"", block[start:end]) if end != -1 else None
    return m.group(1) if m else ""


def parse_feed(raw: bytes, max_items: int) -> list[dict[str, str]]:
    """RSS/Atom items without an XML parser (no entity expansion, no external entities), at most max_items."""
    text = raw.decode("utf-8", "replace")
    low = text.lower()
    out: list[dict[str, str]] = []
    pos = 0
    opening = re.compile(r"<(item|entry)[\s>]")
    while len(out) < max_items and (m := opening.search(low, pos)):
        close = low.find(f"</{m.group(1)}>", m.end())
        if close == -1:
            break  # no closing tag anywhere after this point, so no complete item remains
        block = text[m.start():close]
        pos = close + len(m.group(1)) + 3
        link = _rss_field(block, ["link"]) or _atom_href(block)
        out.append({
            "title": html.unescape(_rss_field(block, ["title"])),
            "link": html.unescape(link),
            "guid": html.unescape(_rss_field(block, ["guid", "id"])) or html.unescape(link),
            "text": _rss_field(block, ["content:encoded", "description", "content", "summary"]),
            "date": _rss_field(block, ["pubDate", "published", "updated", "dc:date"]),
        })
    return out


def src_rss(client: HttpClient, cfg: dict[str, Any], since: float) -> list[dict[str, Any]]:
    s = cfg["sources"]["rss"]
    parts: list[Part] = []
    for feed in s["feeds"]:
        source = "rss-" + re.sub(r"[^a-z0-9]+", "-", feed["name"].lower()).strip("-")

        def build(e: dict[str, str], source: str = source) -> dict[str, Any] | None:
            if not e["link"]:
                return None
            return make_item(cfg, source=source, native_id=digest(e["guid"]), url=e["link"], title=e["title"],
                             text=e["text"], posted=e["date"])

        def fetch(url: str, build: Callable[[Any], dict[str, Any] | None]) -> list[dict[str, Any]]:
            return each(parse_feed(client.get(url), int(s["max_items_per_feed"])), build)

        parts.append((str(feed["name"]), functools.partial(fetch, feed["url"], build)))
    return gather(parts)


def src_himalayas(client: HttpClient, cfg: dict[str, Any], since: float) -> list[dict[str, Any]]:
    s = cfg["sources"]["himalayas"]
    keep = [k.lower() for k in s["keep_employment_types"]]

    def build(j: dict[str, Any]) -> dict[str, Any] | None:
        kind = str(j.get("employmentType") or "").lower()
        url = j.get("applicationLink") or j.get("guid") or ""
        if not any(k in kind for k in keep) or not url:
            return None  # full-time employment is not project work
        return make_item(cfg, source="himalayas", native_id=digest(str(j.get("guid") or url)), url=url,
                         title=j.get("title", ""), text=j.get("excerpt", ""), posted=j.get("pubDate"))

    return each(json.loads(client.get(s["endpoint"], {"limit": s["limit"]}))["jobs"], build)

ADAPTERS: dict[str, Callable[[HttpClient, dict[str, Any], float], list[dict[str, Any]]]] = {
    "freelancer": src_freelancer,
    "discourse": src_discourse,
    "hackernews": src_hackernews,
    "rss": src_rss,
    "himalayas": src_himalayas,
}


# ---------------------------------------------------------------- filtering


def drop_reason(cfg: dict[str, Any], item: dict[str, Any], now: float) -> str | None:
    """Why an item is not a candidate, or None when it should be judged by Nod."""
    if not valid_https_url(item.get("url")):
        return "no valid https link"
    ts = to_ts(item.get("posted_at"))
    if ts is None:
        return "no posting time"
    if ts - now > FUTURE_SLACK_SECONDS:
        return "posting time in the future"
    if now - ts > cfg["windows_hours"][-1] * 3600:
        return "older than the largest window"
    if cfg["_drop_re"].match(item["title"]):  # the title only: a client body may say "no [For Hire] replies"
        return "for-hire or offer tag"
    title = item["title"]
    if cfg["_full_time_re"].search(title) and not cfg["_full_time_exceptions_re"].search(title):  # owner: no full-time jobs
        return "full-time role"
    if cfg["_closed_title_re"].search(title):
        return "marked filled or closed"
    if item.get("reach") in UNREACHABLE:
        return f"cannot reply from your page ({UNREACHABLE[item['reach']]})"
    comments = item.get("comments")
    if type(comments) is int and comments > cfg["reach"]["max_comments"]:
        return f"crowded: {comments} comments or replies already"
    b = item.get("budget") or {}
    usd = b.get("max_usd")
    if usd is not None:
        floor = cfg["budget"]
        if b.get("type") == "hourly" and usd < floor["floor_usd_per_hour"]:
            return "hourly budget below floor"
        if b.get("type") == "fixed" and usd < floor["fixed_min_usd"]:
            return "fixed budget below minimum"
        if b.get("type") in PERIOD_TYPES and b.get("hours") and usd / b["hours"] < floor["floor_usd_per_hour"]:
            return "pay below the hourly floor"
    return None


REACH_KINDS = ("reply", "message_only", "closed")  # what Nod records for a browser post (PLAYBOOK.md)
UNREACHABLE = {"message_only": "only a private message", "closed": "comments closed to pages, or the post is hidden"}
REACH_UNCHECKED = "unchecked"  # a browser post saved without reach
MAX_COMMENTS_SEEN = 1_000_000


SIGNALS = ("service_match", "looks_like_self_promotion", "mentions_unpaid_terms", "avoid_topic", "mentions_full_time",
           "outside_stack", "staffing_contract", "marked_filled")
WARNING_SIGNALS = SIGNALS[1:]  # every signal except service_match counts against a candidate when slots are filled


def add_signals(cfg: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    """Word signals for Nod's judge. None of them drops a post: every word list tried as a filter dropped real
    client posts ("a CRM for our commission-only sales team", "Rails engineer for a 3-month contract")."""
    blob = f"{item['title']}\n{item['text']}"
    item["niches"] = [n["key"] for n in cfg["_niches"] if n["_re"].search(blob)]
    item["service_match"] = bool(cfg["_service_re"].search(blob)) or bool(item["niches"])
    item.setdefault("bids", None)
    item["competition"] = competition(cfg, item["bids"])
    item["looks_like_self_promotion"] = bool(cfg["_offer_re"].search(blob))
    item["mentions_unpaid_terms"] = bool(cfg["_unpaid_terms_re"].search(blob))
    item["avoid_topic"] = bool(cfg["_avoid_topics_re"].search(blob))
    item["mentions_full_time"] = bool(cfg["_full_time_re"].search(blob))
    item["outside_stack"] = bool(cfg["_outside_stack_re"].search(blob))
    item["staffing_contract"] = bool(cfg["_staffing_re"].search(blob))
    item["marked_filled"] = bool(cfg["_filled_re"].search(blob))
    return item


def annotate(item: dict[str, Any], now: float) -> dict[str, Any]:
    ts = to_ts(item["posted_at"])
    item["age_hours"] = round((now - ts) / 3600, 1) if ts else None
    item["keys"] = lead_keys(item)
    return item


# ---------------------------------------------------------------- state


class State:
    """seen.json holds only key hashes and sent dates; candidates.json is rewritten every run."""

    def __init__(self, directory: Path):
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self.seen_path = self.dir / "seen.json"
        self.cand_path = self.dir / "candidates.json"

    def _read(self, path: Path, default: Any) -> Any:
        if not path.exists():
            damaged = sorted(self.dir.glob(f"{path.name}.damaged-*"))
            if damaged:  # never start from empty memory silently after a damaged file was set aside
                raise StateError(f"{path.name} is missing and {damaged[-1].name} exists; restore it from a backup, "
                                 f"or delete the damaged file on purpose to start with empty memory")
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise StateError(f"cannot read {path.name}: {exc}") from exc
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as exc:
            kept = path.with_name(f"{path.name}.damaged-{int(now_ts())}")
            path.replace(kept)
            raise StateError(f"{path.name} was damaged and moved to {kept.name}; restore it from a backup "
                             f"or delete it on purpose to start fresh ({exc})") from exc

    def _write(self, path: Path, data: Any) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=path.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                if isinstance(data, str):
                    fh.write(data)
                else:
                    json.dump(data, fh, ensure_ascii=False, indent=1)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def seen(self) -> dict[str, str]:
        data = self._read(self.seen_path, {"version": STATE_VERSION, "entries": {}})
        entries = data.get("entries") if isinstance(data, dict) else None
        if not isinstance(entries, dict):
            raise StateError("seen.json has an unexpected shape; it was left untouched")
        return entries

    def save_seen(self, entries: dict[str, str]) -> None:
        self._write(self.seen_path, {"version": STATE_VERSION, "entries": entries})

    def candidates(self) -> dict[str, Any]:
        data = self._read(self.cand_path, {"collected_at": None, "candidates": [], "sources": {}})
        if not isinstance(data, dict) or not isinstance(data.get("candidates"), list):
            raise StateError("candidates.json has an unexpected shape; run collect again")
        return data

    def save_candidates(self, data: dict[str, Any]) -> None:
        self._write(self.cand_path, data)

    def _read_soft(self, name: str) -> dict[str, Any]:
        """rotation.json and trends.json only steer extras: a missing or damaged file starts them fresh."""
        try:
            data = json.loads((self.dir / name).read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return {}
        return data if isinstance(data, dict) else {}

    def rotation(self) -> dict[str, Any]:
        return self._read_soft("rotation.json")

    def save_rotation(self, data: dict[str, Any]) -> None:
        self._write(self.dir / "rotation.json", data)

    def trends(self) -> dict[str, Any]:
        data = self._read_soft("trends.json")
        counts, bids = data.get("counts"), data.get("bids")
        return {"counts": counts if isinstance(counts, dict) else {}, "bids": bids if isinstance(bids, dict) else {}}

    def save_trends(self, data: dict[str, Any]) -> None:
        self._write(self.dir / "trends.json", data)

    def save_report(self, text: str) -> Path:
        path = self.dir / "report.txt"
        self._write(path, text)
        return path

    @contextlib.contextmanager
    def locked(self, wait_seconds: float, stale_seconds: float) -> Iterator[None]:
        """One command at a time changes the state files.

        On Linux (Nod) this is an flock, which the kernel releases when a command crashes, so there is no
        stale-lock logic. Elsewhere (development machines) an exclusively created file holds a unique token;
        it is taken over after stale_seconds and removed only by its owner.
        """
        path = self.dir / ".lock"
        give_up = time.monotonic() + wait_seconds
        if sys.platform != "win32":
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= give_up:
                            raise BusyError("another lead-finder command is still working; try again when it "
                                            "has finished") from None
                        time.sleep(0.2)
                yield
            finally:
                os.close(fd)
            return
        token = uuid.uuid4().hex
        while True:
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - path.stat().st_mtime
                    holder = path.read_text(encoding="utf-8")
                except FileNotFoundError:
                    continue
                if age > stale_seconds:
                    with contextlib.suppress(OSError):
                        if path.read_text(encoding="utf-8") == holder:  # not replaced by a new holder meanwhile
                            path.unlink()
                    continue
                if time.monotonic() >= give_up:
                    raise BusyError(f"another lead-finder command has been running for {age:.0f} s; "
                                    "try again when it has finished") from None
                time.sleep(0.2)
                continue
            os.write(fd, token.encode())
            os.close(fd)
            break
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                if path.read_text(encoding="utf-8") == token:
                    path.unlink()

    # A run (collect ... finish) holds .run with a run id; later commands must show it. This stops two runs
    # ("Run now" during a scheduled run) from sharing candidates.json, report.txt and selection.json.

    def _run_file(self) -> dict[str, Any] | None:
        path = self.dir / ".run"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError, RecursionError):
            return {"run_id": None, "started": None}  # unreadable: treated as abandoned below
        return data if isinstance(data, dict) else {"run_id": None, "started": None}

    def start_run(self, now: float, stale_seconds: float) -> tuple[str, bool]:
        current = self._run_file()
        started = to_ts(current.get("started")) if current else None
        # a start time in the future (clock fault) counts as abandoned, or it would block runs until then
        if current and started is not None and -FUTURE_SLACK_SECONDS <= now - started < stale_seconds:
            raise BusyError(f"another lead-finder run started at {iso(started)} is still working; it counts as "
                            f"abandoned after {stale_seconds / 60:.0f} minutes")
        run_id = uuid.uuid4().hex
        self._write(self.dir / ".run", {"run_id": run_id, "started": iso(now)})
        return run_id, current is not None

    def check_run(self, run_id: str | None) -> None:
        current = self._run_file()
        if not run_id or not current or current.get("run_id") != run_id:
            raise BusyError("this run no longer holds the run lock (it finished, or another run took over after "
                            "it was abandoned); start again with collect")

    def end_run(self, run_id: str) -> None:
        self.check_run(run_id)
        (self.dir / ".run").unlink(missing_ok=True)

    def run_info(self) -> dict[str, Any] | None:
        """The run holding the run lock, for status and for releasing a stuck run with finish."""
        return self._run_file()

    def judgments(self, run_id: str) -> tuple[list[Any], list[str]]:
        """What this run judged and noted before, so a second select (after widening) keeps the first pass.

        Per-run scratch, not memory: a missing, damaged or other run's file simply counts as empty.
        """
        try:
            data = json.loads((self.dir / "judged-run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return [], []
        if not isinstance(data, dict) or data.get("run") != run_id:
            return [], []
        judged = data.get("judged")
        notes = data.get("notes")
        return (list(judged) if isinstance(judged, list) else [],
                [n for n in notes if isinstance(n, str)] if isinstance(notes, list) else [])

    def save_judgments(self, run_id: str, judged: list[Any], notes: list[str]) -> None:
        def score(j: dict[str, Any]) -> float:  # an invalid score never replaces a valid one
            v = j.get("score")
            return float(cast(float, v)) if valid_score(v) else float("-inf")

        best: dict[str, dict[str, Any]] = {}  # one entry per id, the highest score: repeated selects stay small
        for j in judged:
            if isinstance(j, dict) and isinstance(j.get("id"), str):
                old = best.get(j["id"])
                if old is None or score(j) > score(old):
                    best[j["id"]] = j
        self._write(self.dir / "judged-run.json", {"run": run_id, "judged": list(best.values()), "notes": notes})

    def save_selection(self, run_id: str, ids: list[str], leads: list[dict[str, Any]] | None = None) -> None:
        """The leads of this run's last select, with their judgments, until mark-sent records them."""
        self._write(self.dir / "selection.json",
                    {"run": run_id, "ids": ids, "leads": [carry_record(lead) for lead in leads or []], "marked": False})

    def mark_selection_sent(self, run_id: str) -> None:
        data = self._read(self.dir / "selection.json", None)
        if isinstance(data, dict) and data.get("run") == run_id:
            self._write(self.dir / "selection.json", {**data, "marked": True})

    def undelivered(self) -> list[dict[str, Any]]:
        """Leads a run selected but never marked as sent (its mark-sent failed, or it was stopped): the next run
        offers them again, so a mistyped command can delay a lead but not lose it. Per-run scratch like
        judged-run.json: a missing, damaged or older-format file counts as none."""
        try:
            data = json.loads((self.dir / "selection.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return []
        if not isinstance(data, dict) or data.get("marked") is not False or not isinstance(data.get("leads"), list):
            return []
        return [lead for lead in data["leads"] if isinstance(lead, dict)]

    def selection(self, run_id: str) -> list[str]:
        data = self._read(self.dir / "selection.json", None)
        if not isinstance(data, dict) or data.get("run") != run_id or not isinstance(data.get("ids"), list):
            raise InputError("this run has no selection yet; run select first")
        return [str(i) for i in data["ids"]]


def is_seen(item: dict[str, Any], seen: dict[str, str]) -> bool:
    return any(k in seen for k in item["keys"])


CARRY_FIELDS = ("id", "source", "url", "title", "text", "posted_at", "budget", "budget_unreadable", "poster_link",
                "bids", "reach", "comments", "score", "reason")
CARRIED_BUDGET_NUMBERS = ("min", "max", "max_usd", "hours")


def carry_record(lead: dict[str, Any]) -> dict[str, Any]:
    """What a selected lead needs to be offered again by the next run (signals and age are worked out again)."""
    return {k: lead[k] for k in CARRY_FIELDS if k in lead}


def carried_budget(budget: Any) -> bool:
    """Whether a stored budget has the shape the rules read: None, or an object whose amounts are numbers."""
    if budget is None:
        return True
    if not isinstance(budget, dict):
        return False
    numbers_ok = all(budget.get(k) is None or (not isinstance(budget.get(k), bool)
                                               and isinstance(budget.get(k), (int, float))
                                               and math.isfinite(budget[k])) for k in CARRIED_BUDGET_NUMBERS)
    return numbers_ok and all(budget.get(k) is None or isinstance(budget.get(k), str) for k in ("type", "currency"))


def carried_item(cfg: dict[str, Any], lead: Any) -> dict[str, Any] | None:
    """A validated, size-limited copy of an undelivered lead, or None when the stored record is unusable
    (selection.json is the helper's own file, but a damaged one must never stop a run)."""
    if not isinstance(lead, dict):
        return None
    if not all(isinstance(lead.get(k), str) and lead.get(k) for k in ("id", "source", "url", "title", "posted_at")):
        return None
    if not valid_score(lead.get("score")) or not isinstance(lead.get("text", ""), str):
        return None
    if not valid_https_url(lead["url"]) or not carried_budget(lead.get("budget")):
        return None
    item: dict[str, Any] = {"id": lead["id"][:300], "source": lead["source"][:80], "url": lead["url"],
                            "title": lead["title"][:300], "text": lead.get("text", "")[: cfg["max_text_chars"]],
                            "posted_at": lead["posted_at"][:40], "budget": lead.get("budget")}
    for flag in ("budget_unreadable", "poster_link"):
        if lead.get(flag) is True:
            item[flag] = True
    if type(lead.get("bids")) is int:
        item["bids"] = lead["bids"]
    if lead.get("reach") in REACH_KINDS or lead.get("reach") == REACH_UNCHECKED:
        item["reach"] = lead["reach"]
    if type(lead.get("comments")) is int and 0 <= lead["comments"] <= MAX_COMMENTS_SEEN:
        item["comments"] = lead["comments"]
    return item


# ---------------------------------------------------------------- commands

POSTER_ID_CHARS = 300  # opening of a post that, with the poster's page, identifies a post shown without its link
SEE_MORE_RE = re.compile(r"(?:(?:\u2026|\.\.\.)\s*(?:see\s+)?more|\bsee\s+more)\W*$", re.IGNORECASE)


def poster_words(text: str) -> str:
    """The words of a post, as stable as copying allows: no trailing "See more", case, punctuation, emoji or
    quote style; letters of every script are kept (a Bengali post must not become empty)."""
    return " ".join(re.sub(r"[\W_]+", " ", SEE_MORE_RE.sub("", text).casefold()).split())


COMPETITION_RANK = {"quiet": 0, "unknown": 1, "normal": 2, "busy": 3}


def utc_day(ts: float) -> date:
    return datetime.fromtimestamp(ts, UTC).date()


def todays_niche(cfg: dict[str, Any], state: State, now: float) -> dict[str, Any] | None:
    """The niche for today's deep search, once per UTC day from rotation.utc_hour_from; None otherwise.
    The niche follows the date, so every niche gets its day in turn even when a run is missed."""
    r = cfg["rotation"]
    moment = datetime.fromtimestamp(now, UTC)
    if not r["enabled"] or moment.hour < r["utc_hour_from"] or state.rotation().get("date") == moment.date().isoformat():
        return None
    niches: list[dict[str, Any]] = cfg["_niches"]
    return niches[moment.date().toordinal() % len(niches)]


def count_niches(client: HttpClient, cfg: dict[str, Any], now: float) -> dict[str, int | None]:
    """Open Freelancer projects per niche posted in the trend window (the API's own total, one request each)."""
    s = cfg["sources"]["freelancer"]
    since = int(now - cfg["trends"]["window_days"] * 86400)
    out: dict[str, int | None] = {}
    for niche in cfg["_niches"]:
        out[niche["key"]] = None
        if client.stop_at is not None and time.monotonic() >= client.stop_at:
            continue  # the collect time limit counts these requests too
        try:
            data = json.loads(client.get(s["endpoint"], {"query": niche["count_query"], "limit": 1,
                                                         "from_time": since, "compact": "true"}))
            total = data["result"]["total_count"]
        except SOURCE_ERRORS:
            continue
        if type(total) is int and total >= 0:
            out[niche["key"]] = total
    return out


def _bid_entry(value: Any) -> bool:
    return (isinstance(value, list) and len(value) == 3 and isinstance(value[0], str) and isinstance(value[1], list)
            and type(value[2]) is int)


def update_bid_history(cfg: dict[str, Any], trends: dict[str, Any], items: list[dict[str, Any]], now: float) -> None:
    """Remember [posted day, niches, bids] per Freelancer project (a hash of its id, no text), latest count wins."""
    t = cfg["trends"]
    bids = {k: v for k, v in trends["bids"].items() if _bid_entry(v)}
    for item in items:
        if type(item.get("bids")) is int and item.get("posted_at"):
            bids[digest(item["id"])] = [str(item["posted_at"])[:10], list(item.get("niches") or []), item["bids"]]
    cutoff = (utc_day(now) - timedelta(days=int(t["bid_keep_days"]))).isoformat()
    newest = sorted(((k, v) for k, v in bids.items() if v[0] >= cutoff), key=lambda kv: kv[1][0], reverse=True)
    trends["bids"] = dict(newest[: int(t["max_bid_posts"])])


def trend_lines(cfg: dict[str, Any], trends: dict[str, Any], now: float) -> list[str]:
    """Report lines: projects per niche in the window, change against the window before, median bids so far."""
    t = cfg["trends"]
    days = int(t["window_days"])
    today = utc_day(now)
    current = trends["counts"].get(today.isoformat())
    before = trends["counts"].get((today - timedelta(days=days)).isoformat())
    current = current if isinstance(current, dict) else {}
    before = before if isinstance(before, dict) else {}
    since = (today - timedelta(days=days)).isoformat()  # posted on one of the last `days` days
    rows: list[tuple[str, int | None, int | None, float | None]] = []
    for niche in cfg["_niches"]:
        key = niche["key"]
        sample = [v[2] for v in trends["bids"].values() if _bid_entry(v) and v[0] > since and key in v[1]]
        median = float(statistics.median(sample)) if sample and len(sample) >= t["min_bid_samples"] else None
        count, earlier = current.get(key), before.get(key)
        rows.append((niche["name"], count if type(count) is int else None, earlier if type(earlier) is int else None,
                     median))
    if all(count is None and median is None for _, count, _, median in rows):
        return []
    lines = [f"Trends for your niches (open Freelancer projects posted in the last {days} days; "
             "fewer bids = less crowded):"]
    for name, count, earlier, median in sorted(rows, key=lambda r: -1 if r[1] is None else r[1], reverse=True):
        parts = [f"{count} projects" if count is not None else "count not available"]
        if count is not None and earlier is not None:
            parts.append(f"{count - earlier:+d} vs the {days} days before")
        if median is not None:
            parts.append(f"median {median:g} bids")
        lines.append(f"- {name}: {', '.join(parts)}")
    medians = [(m, name) for name, _, _, m in rows if m is not None]
    if medians:
        least, name = min(medians)
        lines.append(f"Least crowded now: {name} (median {least:g} bids)")
    return lines


def fair_share(items: list[dict[str, Any]], per_source: int, total: int, today: str | None = None,
               windows: list[int] | None = None) -> list[dict[str, Any]]:
    """At most per_source from each source, so one busy site cannot crowd out the rest. Posts that match a service
    and carry no warning signal come first; then newer posts (the smallest time window that holds them), and only
    inside the same window posts in today's deep-search niche, then the least crowded, then the newest. Without
    the window step, weeks-old quiet projects would take every slot from fresh ones."""
    def window(age: float) -> int:
        return next((n for n, hours in enumerate(windows or []) if age <= hours), len(windows or []))

    def priority(i: dict[str, Any]) -> tuple[bool, int, int, bool, int, float]:
        warnings = sum(bool(i.get(k)) for k in WARNING_SIGNALS)
        in_niche = today is not None and today in (i.get("niches") or [])
        return (not i.get("service_match", True), warnings, window(i["age_hours"]), not in_niche,
                COMPETITION_RANK.get(str(i.get("competition")), 1), i["age_hours"])

    taken: dict[str, int] = {}
    kept = []
    for item in sorted(items, key=priority):
        if taken.get(item["source"], 0) < per_source:
            taken[item["source"]] = taken.get(item["source"], 0) + 1
            kept.append(item)
    return kept[:total]


def run_slot(cfg: dict[str, Any], now: float) -> int:
    """Which of the day's runs this is (0 .. runs_per_day-1): the nearest start of a UTC block of
    24/runs_per_day hours, so a scheduled run that starts a little early or late keeps its slot. With 4 runs
    a day 6 hours apart, each scheduled run gets a different slot."""
    moment = datetime.fromtimestamp(now, UTC)
    runs = int(cfg["browser"]["runs_per_day"])
    block = 1440 / runs  # minutes
    minutes = moment.hour * 60 + moment.minute + moment.second / 60
    return int((minutes + block / 2) // block) % runs


QUOTE_MARKS = '"\u201c\u201d\u201e\u00ab\u00bb'  # straight and typographic double quotes


def plain_query(query: str) -> str:
    """The query without its exact-phrase quotes, for sites whose search ignores or misreads them (Facebook)."""
    return " ".join(re.sub(f"[{QUOTE_MARKS}]", " ", query).split())


def valid_query(query: str) -> bool:
    phrases = query.split('"')[1::2]
    return (bool(plain_query(query)) and query.count('"') % 2 == 0 and all(p.strip() for p in phrases)
            and not re.search(r"[\u201c\u201d\u201e\u00ab\u00bb()]|\b(?:AND|OR|NOT)\b", query))


def browser_plan(cfg: dict[str, Any], now: float) -> dict[str, Any]:
    """The searches Nod runs on each social site this run: the general client searches every run, plus the
    niches whose turn it is (niche n runs in slot n % runs_per_day, so every niche is searched every day)."""
    b = cfg["browser"]
    slot = run_slot(cfg, now)
    niches = [n for i, n in enumerate(cfg["_niches"]) if i % int(b["runs_per_day"]) == slot]
    queries = list(b["general_queries"])
    for n in niches:
        queries += todays_queries(n, int(b["niche_queries_per_run"]), now)
    queries = list(dict.fromkeys(queries))[: int(b["searches_per_site"])]
    searches, planned = [], set()
    for q in queries:  # alternate the sites, so a run that is cut short has still covered every site
        for site in b["social_sites"]:
            text = q if site["exact_phrases"] else plain_query(q)
            if (site["name"], norm(text)) in planned:  # differs from an earlier query only by its quotes
                continue
            planned.add((site["name"], norm(text)))
            enc = urllib.parse.quote(text, safe="")
            searches.append({"site": site["name"], "query": text, "url": site["url"].replace("{query}", enc),
                             "wide_url": site["wide_url"].replace("{query}", enc)})
    deadline = iso(now + float(b["time_budget_minutes"]) * 60)  # a Nod turn is stopped after 30 minutes
    return {"slot": slot, "niches": [n["name"] for n in niches], "deadline": deadline, "searches": searches}


def todays_queries(niche: dict[str, Any], count: int, now: float) -> list[str]:
    """The niche's searches for this run, starting at a different one each UTC day, so all are used in turn."""
    qs = list(niche["browser_queries"])
    start = utc_day(now).toordinal() % len(qs)
    return (qs[start:] + qs[:start])[:count]


def judging_rules(cfg: dict[str, Any]) -> dict[str, Any]:
    """Thresholds the playbook tells Nod to use, so they are set only in config.json."""
    scoring = {k: v for k, v in cfg["scoring"].items() if not k.startswith("_")}
    return {"floor_usd_per_hour": cfg["budget"]["floor_usd_per_hour"], "fixed_min_usd": cfg["budget"]["fixed_min_usd"],
            "hours_per_period": {k: v for k, v in cfg["budget"]["hours_per_period"].items() if not k.startswith("_")},
            "fx_to_usd": {k: v for k, v in cfg["budget"]["fx_to_usd"].items() if not k.startswith("_")},
            "min_leads": cfg["min_leads"], "max_leads": cfg["max_leads"], "max_text_chars": cfg["max_text_chars"],
            "max_pages_per_site": cfg["browser"]["max_pages_per_site"],
            "max_scroll_screens": cfg["browser"]["max_scroll_screens"],
            "max_social_scroll_screens": cfg["browser"]["max_social_scroll_screens"],
            "scroll_until_hours": cfg["browser"]["scroll_until_hours"],
            "wide_scroll_until_hours": cfg["browser"]["wide_scroll_until_hours"],
            "page_load_wait_seconds": cfg["browser"]["page_load_wait_seconds"],
            "browser_time_budget_minutes": cfg["browser"]["time_budget_minutes"],
            "scroll_wait_seconds": cfg["browser"]["scroll_wait_seconds"],
            "pause_seconds": cfg["browser"]["pause_seconds"],
            "score_min": SCORE_MIN, "score_max": SCORE_MAX, "scoring": scoring,
            "max_comments": cfg["reach"]["max_comments"],
            "niches": [n["name"] for n in cfg["_niches"]]}


def cmd_collect(cfg: dict[str, Any], state: State, client: HttpClient, now: float,
                carried: list[Any] | None = None) -> dict[str, Any]:
    seen = state.seen()
    since = now - cfg["windows_hours"][-1] * 3600
    client.stop_at = time.monotonic() + cfg["http"]["collect_deadline_seconds"]
    niche = todays_niche(cfg, state, now)
    run_cfg = {**cfg, "_rotation": niche}
    report: dict[str, Any] = {}
    pool: dict[str, dict[str, Any]] = {}
    known: set[str] = set()
    observed: list[dict[str, Any]] = []  # every post that passed the filters, for the bid history
    dropped: set[str] = set()  # id and link of posts dropped now, so an earlier run's copy is dropped too
    for name, adapter in ADAPTERS.items():
        if not cfg["sources"].get(name, {}).get("enabled"):
            report[name] = {"status": "disabled"}
            continue
        if time.monotonic() >= client.stop_at:
            report[name] = {"status": "error", "error": "not checked: collect time limit reached"}
            continue
        try:
            raw = adapter(client, run_cfg, since)
        except SOURCE_ERRORS as exc:  # one broken source must not stop the others
            report[name] = {"status": "error", "error": f"{type(exc).__name__}: {exc}"[:300]}
            continue
        bad = sum(1 for item in raw if item is BAD_ITEM)
        part_errors = [item["_part_error"] for item in raw if "_part_error" in item]
        raw = [item for item in raw if item is not BAD_ITEM and "_part_error" not in item]
        counts: dict[str, Any] = {"fetched": len(raw), "kept": 0, "already_sent": 0, "duplicate": 0, "dropped": 0,
                                  "malformed": bad}
        if part_errors:
            counts["failed_parts"] = part_errors
        for item in raw:
            if drop_reason(cfg, item, now):
                counts["dropped"] += 1
                dropped.update(identity_keys(item))
                continue
            annotate(add_signals(cfg, item), now)
            observed.append(item)
            if is_seen(item, seen):
                counts["already_sent"] += 1
            elif known.intersection(item["keys"]):
                counts["duplicate"] += 1
            else:
                pool[item["id"]] = item
                known.update(item["keys"])
                counts["kept"] += 1
        report[name] = {"status": "ok", **counts}
    ranked = fair_share(list(pool.values()), cfg["max_candidates_per_source"], cfg["max_candidates"],
                        niche["key"] if niche else None, cfg["windows_hours"])
    carried_judgments = carry_over(cfg, ranked, carried or [], seen, now, dropped)
    trend_report: list[str] = []
    if cfg["trends"]["enabled"]:
        trends = state.trends()
        update_bid_history(cfg, trends, observed, now)
        if niche and cfg["sources"].get("freelancer", {}).get("enabled"):  # once a day, with the deep search
            day = utc_day(now)
            trends["counts"][day.isoformat()] = count_niches(client, cfg, now)
            oldest = (day - timedelta(days=int(cfg["trends"]["keep_days"]))).isoformat()
            trends["counts"] = {k: v for k, v in trends["counts"].items() if isinstance(k, str) and k >= oldest}
            trend_report = trend_lines(cfg, trends, now)
        state.save_trends(trends)
    rotation = ({"niche": niche["key"], "name": niche["name"], "browser_queries": niche["browser_queries"]}
                if niche else None)
    plan = browser_plan(cfg, now)
    state.save_candidates({"collected_at": iso(now), "rules": judging_rules(cfg), "candidates": ranked,
                           "sources": report, "rotation": rotation, "trends": trend_report,
                           "browser_plan": plan, "searched": [], "carried_judgments": carried_judgments})
    if niche and report.get("freelancer", {}).get("status") in ("ok", "disabled"):  # else retry on the next run
        state.save_rotation({"date": utc_day(now).isoformat(), "niche": niche["key"]})
    return {"ok": True, "candidates": len(ranked), "carried_over": len(carried_judgments),
            "file": str(state.cand_path), "sources": report,
            "deep_search": rotation["name"] if rotation else None,
            "browser_searches": len(plan["searches"]), "browser_niches": plan["niches"]}


def identity_keys(item: dict[str, Any]) -> set[str]:
    """The keys that name one post exactly (source id and link); fingerprints may be shared by other posts."""
    return {k for k in lead_keys(item) if not k.startswith(("txt:", "poster:"))}


def carry_over(cfg: dict[str, Any], ranked: list[dict[str, Any]], carried: list[Any], seen: dict[str, str],
               now: float, dropped: set[str] | None = None) -> list[dict[str, Any]]:
    """Put leads an earlier run selected but never marked as sent back among the candidates (outside the candidate
    cap: they are at most max_leads) and return their earlier judgments for select. A lead already sent, now too
    old or now against the rules is left out. One this run found again (same id or same link) keeps this run's
    copy, which takes over the earlier judgment; a body fingerprint alone may be a shared template, so then both
    stay and select counts the post once."""
    judgments: list[dict[str, Any]] = []
    by_id = {c["id"]: c for c in ranked}
    by_link = {k: c for c in ranked for k in c["keys"] if k.startswith("url:")}
    for lead in carried:
        item = carried_item(cfg, lead)
        if item is None or drop_reason(cfg, item, now):
            continue
        item = annotate(add_signals(cfg, item), now)
        if is_seen(item, seen) or (dropped and dropped.intersection(identity_keys(item))):
            continue  # sent since, or this run's copy now breaks a rule (crowded, closed): the stored copy is stale
        current = by_id.get(item["id"]) or next((by_link[k] for k in item["keys"] if k in by_link), None)
        if current is None:
            current = item
            ranked.append(current)
            by_id[current["id"]] = current
        elif current.get("carried_over"):
            continue  # two stored records of one post
        current["carried_over"] = True
        judgments.append({"id": current["id"], "title": current["title"], "score": lead["score"],
                          "reason": str(lead.get("reason", ""))[:300]})
    return judgments


REQUIRED_BROWSER_FIELDS = ("source", "url", "title", "text", "posted_at")
# "post": url is the post's own link. "poster": the page does not show one (LinkedIn and Facebook search
# results without clicking), so url is the poster's or group's page and the post is told apart by its text.
LINK_KINDS = ("post", "poster")


def cmd_add(cfg: dict[str, Any], state: State, input_path: Path, now: float) -> dict[str, Any]:
    try:
        incoming = json.loads(input_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, RecursionError) as exc:
        raise InputError(f"cannot read {input_path}: {exc}") from exc
    searched: list[Any] = []
    if isinstance(incoming, dict):  # {"posts": [...], "searched": [{"site", "query", "posts_seen"}, ...]}
        searched = incoming.get("searched", [])
        incoming = incoming.get("posts", [] if "searched" in incoming else None)
        if not isinstance(searched, list):
            raise InputError("searched must be a list of {site, query, posts_seen}")
    if not isinstance(incoming, list):
        raise InputError("input must be a JSON list of posts, or {\"posts\": [...], \"searched\": [...]}")
    seen = state.seen()
    data = state.candidates()
    planned = planned_searches(data.get("browser_plan"))
    earlier = data.get("searched")
    log = {(e["site"], e["query"], e["wide"]): e for e in (earlier if isinstance(earlier, list) else [])
           if valid_search(e)}
    bad_searches = unplanned = 0
    for e in searched:
        entry = ({"site": e.get("site"), "query": e.get("query"), "posts_seen": e.get("posts_seen"),
                  "wide": e.get("wide", False)} if isinstance(e, dict) else None)
        if entry is None or not valid_search(entry):
            bad_searches += 1
            continue
        key = planned.get((norm(entry["site"]), norm(entry["query"])))
        if key is None:
            unplanned += 1  # only searches from this run's plan are kept, so junk cannot push them out
            continue
        entry.update(site=key[0], query=key[1])  # spelled as in the plan
        log[(key[0], key[1], entry["wide"])] = entry  # the latest count for a search wins
    data["searched"] = list(log.values())  # at most two per planned search (normal and wide)
    known = {k for c in data["candidates"] for k in c["keys"]}
    added, results = [], []
    for raw in incoming:
        if not isinstance(raw, dict) or any(not isinstance(raw.get(f), str) for f in REQUIRED_BROWSER_FIELDS):
            results.append({"url": str(raw.get("url") if isinstance(raw, dict) else raw)[:200],
                            "result": "rejected: needs source, url, title, text and posted_at as text"})
            continue
        link = raw.get("link", "post")
        if link not in LINK_KINDS:
            results.append({"url": str(raw["url"])[:200], "result": "rejected: link must be \"post\" or \"poster\""})
            continue
        if not valid_https_url(raw["url"]):
            results.append({"url": repr(raw["url"])[:200], "result": "dropped: no valid https link"})
            continue
        ignored = []  # a misrecorded field costs the field, never the post
        reach = raw.get("reach", REACH_UNCHECKED)
        if reach not in REACH_KINDS and reach != REACH_UNCHECKED:
            ignored.append("reach must be \"reply\", \"message_only\" or \"closed\"")
            reach = REACH_UNCHECKED
        comments = raw.get("comments")
        if comments is not None and (type(comments) is not int or not 0 <= comments <= MAX_COMMENTS_SEEN):
            ignored.append("comments must be a whole number")
            comments = None
        source = re.sub(r"[^a-z0-9]+", "-", raw["source"].lower()).strip("-")[:40] or "browser"
        native = canonical_url(raw["url"])
        if link == "poster":  # the same poster's other posts must stay separate leads
            native += "\n" + (poster_words(raw["text"]) or poster_words(raw["title"]))[:POSTER_ID_CHARS]
        budget, budget_problem = browser_budget(cfg, raw.get("budget"))
        item = make_item(cfg, source=source, native_id=digest(native), url=raw["url"],
                         title=raw["title"], text=raw["text"], posted=raw["posted_at"], budget=budget)
        if link == "poster":
            item["poster_link"] = True
        item["reach"] = reach
        if comments is not None:
            item["comments"] = comments
        if budget_problem:  # the post names pay that could not be read: never report it as "not stated"
            item["budget_unreadable"] = True
        reason = "full-time role" if says_full_time(raw.get("budget")) else drop_reason(cfg, item, now)
        if reason:
            stale = forget_carried(data, identity_keys(item))
            results.append({"url": raw["url"], "result": f"dropped: {reason}"
                            + (" (the copy an earlier run chose is dropped too)" if stale else "")})
            continue
        annotate(add_signals(cfg, item), now)
        if is_seen(item, seen):
            results.append({"url": raw["url"], "result": "already sent before"})
        elif known.intersection(item["keys"]):
            results.append({"url": raw["url"], "result": "duplicate of a current candidate"})
        else:
            known.update(item["keys"])
            added.append(item)
            note = f"added (budget ignored: {budget_problem})" if budget_problem else "added"
            if ignored:
                note += f" ({'; '.join(ignored)}: left out)"
            results.append({"url": raw["url"], "result": note, "id": item["id"]})
    data["candidates"] = sorted(data["candidates"] + added, key=lambda i: i["age_hours"])
    state.save_candidates(data)
    return {"ok": True, "added": len(added), "results": results, "candidates": len(data["candidates"]),
            "searches_logged": len(data["searched"]), "searches_rejected": bad_searches,
            "searches_not_in_plan": unplanned}


def forget_carried(data: dict[str, Any], keys: set[str]) -> bool:
    """Remove a carried lead (and its earlier judgment) whose post this run found again breaking a rule."""
    stale = {c["id"] for c in data["candidates"] if c.get("carried_over") and keys.intersection(identity_keys(c))}
    if stale:
        data["candidates"] = [c for c in data["candidates"] if c["id"] not in stale]
        judged = data.get("carried_judgments")
        if isinstance(judged, list):
            data["carried_judgments"] = [j for j in judged if not (isinstance(j, dict) and j.get("id") in stale)]
    return bool(stale)


def norm(text: str) -> str:
    """Compare site names and queries the way a person would: case, extra spaces and quotes do not matter."""
    return " ".join(re.sub(f"[{QUOTE_MARKS}'\u2018\u2019]", " ", text).split()).casefold()


def planned_searches(plan: Any) -> dict[tuple[str, str], tuple[str, str]]:
    """(site, query) of every planned search, normalized, mapped to the spelling in the plan."""
    if not isinstance(plan, dict) or not isinstance(plan.get("searches"), list):
        return {}
    return {(norm(s["site"]), norm(s["query"])): (s["site"], s["query"]) for s in plan["searches"]
            if isinstance(s, dict) and isinstance(s.get("site"), str) and isinstance(s.get("query"), str)}


def valid_search(e: Any) -> bool:
    """One logged browser search: which site, which query, how many posts Nod read, and whether it was the
    wider date filter."""
    return (isinstance(e, dict) and isinstance(e.get("site"), str) and 0 < len(e["site"].strip()) <= 40
            and isinstance(e.get("query"), str) and 0 < len(e["query"].strip()) <= 200
            and type(e.get("posts_seen")) is int and 0 <= e["posts_seen"] <= 100_000
            and isinstance(e.get("wide"), bool))


def search_counts(plan: Any, searched: Any) -> list[tuple[str, int, int, int]]:
    """Per planned site: (site, planned searches done, planned searches, posts read). A planned search counts as
    done when it was logged with the normal or the wider date filter."""
    if not isinstance(plan, dict) or not isinstance(plan.get("searches"), list):
        return []
    logged = [e for e in (searched if isinstance(searched, list) else []) if valid_search(e)]
    known = planned_searches(plan)
    counts = []
    for site in dict.fromkeys(site for site, _ in known.values()):
        planned = [q for s, q in known.values() if s == site]
        mine = [e for e in logged if known.get((norm(e["site"]), norm(e["query"])), ("", ""))[0] == site]
        counts.append((site, len({norm(e["query"]) for e in mine}), len(planned), sum(e["posts_seen"] for e in mine)))
    return counts


def search_lines(plan: Any, searched: Any) -> list[str]:
    """Report lines: per planned site, how many of its planned searches Nod says it ran and how many posts it read."""
    return [f"{_safe(str(site))[:40]}: {done} of {planned} planned searches done, {read} posts read"
            for site, done, planned, read in search_counts(plan, searched)]


DASHES_RE = re.compile("[\u2010-\u2015\u2212]")  # a model may write "sign\u2011in" with a non-breaking hyphen
# Notes that say a site needs the owner to sign in again; plain status ("signed in", "no login needed", "decided not
# to sign in") must not raise the alarm on every run.
SIGN_IN_RE = re.compile(
    r"(?<!no )(?<!not )(?<!n't )(?<!never )"
    r"\b(?:needs?|requires?|required|asks? for|asked for|asked|wants?|must)\s+(?:(?:me|you|us|the owner)\s+)?"
    r"(?:to\s+)?(?:a\s+)?(?:re-?)?(?:sign|log)(?:ging|ing)?\s*-?\s*(?:in|on)\b"
    r"|\blog\s*-?\s*in\s+or\s+sign\s*-?\s*up\b|\bredirected\s+to\s+(?:the\s+|a\s+)?(?:sign|log)\s*-?\s*in\b"
    r"|(?<!no )\b(?:sign|log)\s*-?\s*(?:in|on)\s+(?:page|wall|screen|prompt|form|required|needed)\b"
    r"|(?<!no )\blogin\s+(?:page|wall|screen|prompt|form|required|needed)\b"
    r"|\b(?:signed|logged)\s*-?\s*(?:out|off)\b|\bnot\s+(?:signed|logged)\s*-?\s*in\b"
    r"|\bauth\s*-?\s*wall\b|\bsign\s*-?\s*up\s+wall\b|\bsession\s+(?:expired|ended|timed out)\b",
    re.IGNORECASE)


def run_warnings(plan: Any, searched: Any, notes: list[str]) -> list[str]:
    """Warnings for the top of the report, so a half-empty run never looks like a normal quiet day: a site that
    asked for sign-in (from the run's notes) and a planned site where no search ran at all."""
    lines = []
    sign_in = [_safe(n.strip()[:200]) for n in notes if SIGN_IN_RE.search(DASHES_RE.sub("-", n))]
    if sign_in:
        lines.append("ACTION NEEDED: sign in again in Nod's browser; until then these searches find nothing:")
        lines += [f"- {n}" for n in sign_in]
    for site, done, planned, _read in search_counts(plan, searched):
        if done == 0 and planned:
            lines.append(f"Warning: {_safe(str(site))[:40]}: none of its {planned} planned searches ran")
    return lines


def choose(cfg: dict[str, Any], qualified: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Smallest window that holds >= min_leads qualified leads; best score first (quiet projects get a small bonus,
    busy ones a penalty), then newest."""
    c = cfg["competition"]
    bonus = {"quiet": c["quiet_bonus"], "busy": -c["busy_penalty"]}
    order = sorted(qualified, key=lambda i: (-(i["score"] + bonus.get(str(i.get("competition")), 0)), i["age_hours"]))
    # Leads an earlier run chose but could not deliver come first, whatever this run's window: leaving them out
    # here would lose them, because this select replaces that run's selection.
    carried = [i for i in order if i.get("carried_over")][: cfg["max_leads"]]
    fresh = [i for i in order if not i.get("carried_over")]
    room = cfg["max_leads"] - len(carried)

    def ranked(chosen: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ids = {i["id"] for i in chosen}
        return [i for i in order if i["id"] in ids]

    for hours in cfg["windows_hours"]:
        inside = [i for i in fresh if i["age_hours"] <= hours]
        if len(carried) + len(inside) >= cfg["min_leads"]:
            chosen = inside[:room]
            # Free slots go to older qualified leads, best first: a weak fresh lead must not hide a stronger one
            # posted a few hours earlier, which a later run may never offer again (owner review, 5 December 2026).
            ids = {i["id"] for i in chosen}
            chosen += [i for i in fresh if i["id"] not in ids][: room - len(chosen)]
            return f"{hours}h", ranked(carried + chosen)
    return "all", ranked(carried + fresh[:room])


def _age(hours: float) -> str:
    if hours < 1:
        return "under 1 hour ago"
    if hours < 48:
        n = round(hours)
        return f"{n} hour{'s' if n != 1 else ''} ago"
    return f"{round(hours / 24)} days ago"


UNREADABLE_BUDGET = "stated in the post (see the link)"


def _budget(b: dict[str, Any] | None) -> str:
    if not b or (b.get("min") is None and b.get("max") is None):
        return "not stated"
    low, high, cur = b.get("min"), b.get("max"), str(b.get("currency") or "")

    def num(value: Any) -> str:  # plain digits: 1200000, never 1.2e+06
        if isinstance(value, bool) or not isinstance(value, float) or not math.isfinite(value):
            return str(value)[:20]  # ints print as digits already; math on a huge int would overflow
        return f"{value:.0f}" if float(value).is_integer() else f"{value:.2f}".rstrip("0").rstrip(".")

    if low is not None and high is not None and low != high:
        amount = f"{num(low)}-{num(high)}"
    else:
        amount = num(high if high is not None else low)
    unit = BUDGET_UNITS.get(str(b.get("type")), "")
    return f"{cur} {amount} {unit}".strip()


def _window_label(window: str, first_window: int) -> str:
    if window == "all":
        return "all collected posts (no smaller window had enough)"
    hours = int(window.rstrip("h"))
    span = f"{hours} hours" if hours < 48 else f"{hours // 24} days"
    return f"last {span}" if hours == first_window else f"widened to {span}"


def _safe(text: str) -> str:
    """One line, with characters Slack would read as links, mentions or commands neutralised."""
    one_line = " ".join(text.split())
    return SLACK_MENTION.sub(r"(at)\1", one_line.replace("<", "\u2039").replace(">", "\u203a"))


def _bids(lead: dict[str, Any]) -> str:
    bids = lead.get("bids")
    if type(bids) is not int:
        return ""
    level = str(lead.get("competition"))
    return f" | Bids so far: {bids}" + (f" ({level})" if level in ("quiet", "busy") else "")


def _reach(lead: dict[str, Any]) -> str:
    """How the owner can answer the post and how many already did, or "" when nothing is known."""
    parts = []
    if lead.get("reach") == "reply":
        parts.append("Reach: a public reply is possible")
    elif lead.get("reach") == REACH_UNCHECKED:
        parts.append("Reach: not checked (open the post before replying)")
    if type(lead.get("comments")) is int:
        n = lead["comments"]
        parts.append(f"{n} {'comment or reply' if n == 1 else 'comments or replies'} so far")
    return "   " + " | ".join(parts) if parts else ""


def format_report(picked: list[dict[str, Any]], window: str, qualified: int, sources: dict[str, Any],
                  notes: list[str], min_leads: int, first_window: int, *, rotation: Any = None,
                  trends: Any = None, searches: list[str] | None = None, warnings: list[str] | None = None) -> str:
    """Plain-text report for Telegram and Slack; the model posts it as written."""
    if picked:
        plural = "s" if len(picked) != 1 else ""
        earlier = sum(bool(lead.get("carried_over")) for lead in picked)
        found = f", {earlier} of them found by an earlier run" if earlier else ""  # older than the window
        hours = int(window.rstrip("h")) if window.endswith("h") else None
        older = sum(1 for lead in picked if hours is not None and not lead.get("carried_over")
                    and lead["age_hours"] > hours)
        found += f", {older} of them posted earlier" if older else ""
        lines = [f"Lead finder: {len(picked)} new lead{plural} ({_window_label(window, first_window)}{found})", ""]
    else:
        lines = ["Lead finder: no new qualifying leads this run", ""]
    if warnings:
        lines += [*warnings, ""]
    if isinstance(rotation, dict) and rotation.get("name"):
        lines += [f"Deep search today: {_safe(str(rotation['name']))[:80]}", ""]
    for n, lead in enumerate(picked, 1):
        pay = UNREADABLE_BUDGET if lead.get('budget_unreadable') else _budget(lead.get('budget'))
        lines += [f"{n}. {_safe(lead['title'])}",
                  f"   {lead['source']}, posted {_age(lead['age_hours'])} | Budget: {_safe(pay)}"
                  f"{_bids(lead)}",
                  f"   Why: {_safe(lead.get('reason') or 'fits your services')}"
                  + (" (found by an earlier run that could not deliver it)" if lead.get("carried_over") else "")]
        lines += [x for x in (_reach(lead), f"   Proof: {_safe(lead['proof'])}" if lead.get("proof") else "") if x]
        lines += [("   Poster's page (the post's own link was not shown): " if lead.get("poster_link") else "   ")
                  + _safe(lead["url"]), ""]
    if 0 < len(picked) < min_leads:
        lines += [f"Only {qualified} qualifying lead{'s' if qualified != 1 else ''} found in every window checked.", ""]
    if isinstance(trends, list) and trends:
        lines += [_safe(str(t))[:200] for t in trends] + [""]
    ok = [name for name, v in sources.items() if v.get("status") == "ok"]
    failed = [f"{name} ({str(v.get('error', ''))[:60]})" for name, v in sources.items() if v.get("status") == "error"]
    failed += [f"{name} part {str(part)[:60]}" for name, v in sources.items() for part in v.get("failed_parts", [])]
    failed = [_safe(f) for f in failed]  # error text can repeat what a server sent (a redirect address)
    lines.append("Checked: " + (", ".join(ok) or "none"))
    if failed:
        lines.append("Failed: " + "; ".join(failed))
    lines += searches or []
    lines += [_safe(n.strip()[:300]) for n in notes if n.strip()]
    return "\n".join(lines).strip() + "\n"


def valid_score(score: Any) -> bool:
    return (isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(score)
            and SCORE_MIN <= score <= SCORE_MAX)


def read_judged(input_path: Path) -> list[Any]:
    try:
        judged = json.loads(input_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, RecursionError) as exc:
        raise InputError(f"cannot read {input_path}: {exc}") from exc
    if not isinstance(judged, list):
        raise InputError("input must be a JSON list of {id, score, reason}")
    return judged


TITLE_CHECK_CHARS = 40  # opening of a candidate's title that a judgment must repeat


def same_title(given: Any, actual: str) -> bool:
    """Whether a judgment's title is the candidate's own title: its opening, ignoring case, punctuation and emoji."""
    if not isinstance(given, str):
        return False
    want = poster_words(actual)[:TITLE_CHECK_CHARS]
    return poster_words(given)[: len(want)] == want


def cmd_select(cfg: dict[str, Any], state: State, input_path: Path, notes: list[str] | None = None,
               earlier: list[Any] | None = None) -> dict[str, Any]:
    """Pick the leads from this judged file plus any judgments made earlier in the same run."""
    judged = (earlier or []) + read_judged(input_path)
    by_id = {c["id"]: c for c in state.candidates()["candidates"]}
    seen = state.seen()
    best: dict[str, dict[str, Any]] = {}
    unknown, mismatched, rejected = [], [], set()
    for j in judged:
        score = j.get("score") if isinstance(j, dict) else None
        jid = j.get("id") if isinstance(j, dict) else None
        if (type(score) in (int, float) and score == 0 and isinstance(jid, str) and jid in by_id
                and same_title(j.get("title"), by_id[jid]["title"])):
            rejected.add(jid)  # score 0: this run's judge leaves it out, whatever an earlier judgment said
            continue
        if not valid_score(score) or not isinstance(jid, str) or jid not in by_id:
            unknown.append(str(jid if isinstance(j, dict) else j)[:120])
            continue
        given = j.get("title")
        if given is not None and not same_title(given, by_id[jid]["title"]):
            mismatched.append(jid)  # the judgment was written for another post (ids taken from an old list)
            continue
        cand, value = by_id[jid], float(cast(float, score))
        if is_seen(cand, seen) or (jid in best and best[jid]["score"] >= value):
            continue  # judged twice (e.g. after widening): keep the higher score once
        best[jid] = {**cand, "score": value, "reason": str(j.get("reason", ""))[:300]}
    qualified: list[dict[str, Any]] = []
    used: set[str] = set()
    for jid in rejected:
        best.pop(jid, None)
    # A lead an earlier run chose wins over a post sharing its body text: dropping it here would lose it.
    for lead in sorted(best.values(), key=lambda i: (not i.get("carried_over"), -i["score"], i["age_hours"])):
        if used.isdisjoint(lead["keys"]):  # the same post under two ids counts once
            used.update(lead["keys"])
            qualified.append(lead)
    window, picked = choose(cfg, qualified)
    proof = cfg["proof_by_niche"]
    for lead in picked:  # copies made above: the candidates file is not changed
        found = next((proof[n].strip() for n in lead.get("niches", []) if str(proof.get(n, "")).strip()), "")
        if found:
            lead["proof"] = found
    data = state.candidates()
    warnings = run_warnings(data.get("browser_plan"), data.get("searched"), notes or [])
    report = format_report(picked, window, len(qualified), data.get("sources", {}), notes or [],
                           cfg["min_leads"], cfg["windows_hours"][0], rotation=data.get("rotation"),
                           trends=data.get("trends"),
                           searches=search_lines(data.get("browser_plan"), data.get("searched")), warnings=warnings)
    report_path = state.save_report(report)
    return {"ok": True, "window": window, "selected_ids": [p["id"] for p in picked], "qualified": len(qualified),
            "shortfall": len(picked) < cfg["min_leads"], "unknown_ids": unknown, "title_mismatch_ids": mismatched,
            "rejected_ids": sorted(rejected), "warnings": warnings,
            "report_file": str(report_path),
            "report": report, "_picked": picked}


def cmd_mark_sent(cfg: dict[str, Any], state: State, ids: list[str], now: float) -> dict[str, Any]:
    by_id = {c["id"]: c for c in state.candidates()["candidates"]}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise InputError(f"not in candidates.json: {missing}")
    seen = state.seen()
    stamp = iso(now)
    for i in ids:
        for key in by_id[i]["keys"]:
            seen[key] = stamp
    cutoff = now - float(cfg["retention_days"]) * 86400
    # Text fingerprints expire sooner: a shared opening (a forum template) must not block posts for a year.
    text_cutoff = now - float(cfg["text_key_retention_days"]) * 86400
    # Poster-page keys only need to catch a re-copy of a post young enough to be collected (largest window).
    poster_cutoff = now - float(cfg["windows_hours"][-1] + POSTER_KEY_MARGIN_HOURS) * 3600

    def keep_from(key: str) -> float:
        return poster_cutoff if key.startswith("poster:") else text_cutoff if key.startswith("txt:") else cutoff

    seen = {k: v for k, v in seen.items() if (to_ts(v) or now) >= keep_from(k)}
    state.save_seen(seen)
    return {"ok": True, "marked": len(ids), "remembered_keys": len(seen)}


def cmd_status(state: State) -> dict[str, Any]:
    seen = state.seen()
    data = state.candidates()
    dates = sorted(seen.values())
    hashes = {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()
              for name in REPORTED_FILES if (HERE / name).exists()}
    return {"ok": True, "remembered_keys": len(seen), "first_sent": dates[0] if dates else None,
            "last_sent": dates[-1] if dates else None, "last_collect": data.get("collected_at"),
            "candidates": len(data.get("candidates", [])), "run_in_progress": state.run_info(), "sha256": hashes}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=HERE / "config.json")
    parser.add_argument("--state-dir", type=Path, default=HERE / "state")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("collect", help="starts a run and prints its run id")
    run_help = "the run id printed by collect"
    add = sub.add_parser("add")
    add.add_argument("input", type=Path, help="JSON list of {source,url,title,text,posted_at}, or {\"posts\": [...], "
                     "\"searched\": [{site,query,posts_seen,wide}]}")
    sel = sub.add_parser("select")
    sel.add_argument("input", type=Path, help="JSON list of {id,score,reason} for qualified leads")
    sel.add_argument("--note", action="append", default=[], help="extra report line, e.g. 'Skipped: LinkedIn (needs sign-in)'")
    mark = sub.add_parser("mark-sent", help="remember the leads of this run's last select")
    fin = sub.add_parser("finish", help="end the run and release the run lock")
    for p in (add, sel, mark, fin):
        p.add_argument("--run", required=True, help=run_help)
    sub.add_parser("status")
    # A model typing a command can add a stray word ("mark-sent --run <id> schema", seen 1-2 December 2026).
    # Extra words are ignored and reported instead of failing the run; --run itself is still checked strictly.
    args, ignored = parser.parse_known_args(argv)
    options = [a for a in ignored if a.startswith("-")]
    if options:  # a misspelt or misplaced option ("--notes", "--state-dir" after the command) is meant, not stray
        parser.error(f"unknown option(s): {' '.join(options[:5])}")
    try:
        cfg = load_config(args.config)
        state = State(args.state_dir)
        now = now_ts()
        if args.command == "status":
            out = cmd_status(state)
        else:
            lock = cfg["lock"]
            with state.locked(lock["wait_seconds"], lock["stale_seconds"]):
                if args.command == "collect":
                    run_id, took_over = state.start_run(now, lock["run_stale_seconds"])
                    # printed at once, so a collect that is killed still leaves its id visible (also in status)
                    print(json.dumps({"run": run_id}), file=sys.stderr, flush=True)
                    try:
                        out = cmd_collect(cfg, state, HttpClient(cfg), now, state.undelivered())
                    except BaseException:
                        state.end_run(run_id)
                        raise
                    out.update(run=run_id, took_over_abandoned_run=took_over)
                else:
                    state.check_run(args.run)
                    if args.command == "add":
                        out = cmd_add(cfg, state, args.input, now)
                    elif args.command == "select":
                        earlier, earlier_notes = state.judgments(args.run)
                        notes = list(dict.fromkeys(earlier_notes + args.note))  # notes of the first pass stay
                        carried = state.candidates().get("carried_judgments")
                        carried = [j for j in carried if isinstance(j, dict)] if isinstance(carried, list) else []
                        out = cmd_select(cfg, state, args.input, notes, carried + earlier)
                        state.save_judgments(args.run, earlier + read_judged(args.input), notes)
                        state.save_selection(args.run, out["selected_ids"], out.pop("_picked"))
                    elif args.command == "mark-sent":
                        out = cmd_mark_sent(cfg, state, state.selection(args.run), now)
                        state.mark_selection_sent(args.run)
                    else:
                        pending = len(state.undelivered())
                        state.end_run(args.run)
                        out = {"ok": True, "finished": True}
                        if pending:
                            out["undelivered"] = pending
                            out["note"] = (f"{pending} selected lead(s) are not marked as sent; the next run offers "
                                           "them again with their judgment")
    except InputError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
    except StateError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 3
    except BusyError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 4
    if ignored:
        out["ignored_arguments"] = ignored[:10]
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
