"""Opt-in grouped US day aggregates; private database, one request per session."""
import argparse
import json
import os
from email.utils import parsedate_to_datetime
from contextlib import closing
from datetime import date, datetime, time, timezone
from math import inf
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from daily_store import connect, sessions, store

PROVIDER = "massive_grouped_split_adjusted_v1"
ENDPOINT = "https://api.massive.com/v2/aggs/grouped/locale/us/market/stocks/"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_day(day, key):
    url = ENDPOINT + date.fromisoformat(day).isoformat() + "?adjusted=true&include_otc=false"
    request = Request(url, headers={"Authorization": "Bearer " + key})
    with build_opener(NoRedirect()).open(request, timeout=30) as reply:
        payload = reply.read(30_000_001)
    if len(payload) > 30_000_000:
        raise ValueError("Grouped response is too large")
    return json.loads(payload)


def adapt(payload, day, received):
    bars = payload.get("results")
    status = payload.get("status")
    release = datetime.combine(date.fromisoformat(day), time(20, 15), ZoneInfo("America/New_York"))
    ready = status == "OK" or (status == "DELAYED" and datetime.fromisoformat(received) >= release)
    if (not ready or payload.get("adjusted") is not True
            or not isinstance(bars, list) or not bars or payload.get("next_url")
            or payload.get("resultsCount") != len(bars)):
        raise ValueError("Incomplete or unadjusted grouped response")
    for item in bars:
        ts = datetime.fromtimestamp(item["t"] / 1000, tz=timezone.utc)
        yield dict(date=day, symbol=item["T"], open=item["o"], high=item["h"], low=item["l"],
                   close=item["c"], volume=item["v"], adjustment="provider_split_adjusted",
                   vwap=item.get("vw"), transaction_count=item.get("n"),
                   dollar_volume=item["vw"] * item["v"] if item.get("vw") is not None else None,
                   received=received, source_time=ts.isoformat())


def retry_delay(attempt, retry_after=None, now=None):
    backoff = float(min(120, 2 ** attempt))
    if retry_after is None:
        return backoff
    try:
        delay = int(retry_after)
    except ValueError:
        try:
            delay = (parsedate_to_datetime(retry_after) - (now or datetime.now(timezone.utc))).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return backoff
    return max(delay, backoff)


def main():
    import exchange_calendars as xcals

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("--max-requests", type=int, default=1)
    parser.add_argument("--max-retries", type=int, default=3)
    parser.add_argument("--attempt-log", type=Path, help="Append sanitized JSON request metrics")
    args = parser.parse_args()
    if not 1 <= args.max_requests <= 250:
        parser.error("--max-requests must be in 1..250")
    if not 0 <= args.max_retries <= 5:
        parser.error("--max-retries must be in 0..5")
    key = os.environ.get("MASSIVE_API_KEY")
    if not key:
        parser.exit(2, "未配置 MASSIVE_API_KEY，没有发送请求。\n")
    next_request = -inf
    with closing(connect(args.database)) as db:
        pending = sessions(xcals.get_calendar("XNYS"), datetime.now(timezone.utc), args.start.isoformat(),
                           release=time(20, 15))
        checkpoint = {row[0] for row in db.execute("SELECT session FROM completed_batch WHERE provider=?",
                                                  (PROVIDER,))}
        requests = 0
        for day in (day for day in reversed(pending) if day not in checkpoint):
            for attempt in range(args.max_retries + 1):
                if requests >= args.max_requests:
                    return
                sleep(max(0, next_request - monotonic()))
                started = monotonic()
                next_request = started + 13
                requests += 1
                result = dict(provider=PROVIDER, session=day, attempt=attempt + 1, state="failed")
                delay = None
                try:
                    payload = request_day(day, key)
                    result["returned_rows"] = payload.get("resultsCount")
                    result["provider_status"] = payload.get("status")
                    received = datetime.now(timezone.utc).isoformat()
                    count = store(db, PROVIDER, adapt(payload, day, received), complete_on=day)
                    result.update(state="committed", stored_rows=count, http_status=200)
                    print(day, count, flush=True)
                except HTTPError as exc:
                    result["http_status"] = exc.code
                    if exc.code == 429 or 500 <= exc.code <= 599:
                        delay = retry_delay(attempt + 1, exc.headers.get("Retry-After") if exc.headers else None)
                except (URLError, TimeoutError, ConnectionError) as exc:
                    result["reason"] = type(exc).__name__
                    delay = retry_delay(attempt + 1)
                except (ValueError, KeyError, TypeError) as exc:
                    result["reason"] = type(exc).__name__
                finally:
                    result.update(elapsed_seconds=round(monotonic() - started, 3),
                                  logged_at=datetime.now(timezone.utc).isoformat())
                    if delay is not None:
                        result["retry_after_seconds"] = delay
                    if args.attempt_log:
                        with args.attempt_log.open("a", encoding="utf-8") as log:
                            log.write(json.dumps(result) + "\n")
                if result["state"] == "committed":
                    break
                if delay is None or delay > 300 or attempt == args.max_retries or requests >= args.max_requests:
                    detail = result.get("http_status", result.get("reason", "unknown"))
                    parser.exit(1, f"{day}: {detail}，已保留之前的检查点。\n")
                next_request = max(next_request, monotonic() + delay)


if __name__ == "__main__":
    main()
