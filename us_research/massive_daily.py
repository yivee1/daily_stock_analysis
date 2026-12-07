"""Opt-in grouped US day aggregates; private database, one request per session."""
import argparse
import json
import os
from contextlib import closing
from datetime import date, datetime, time, timezone
from math import inf
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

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
    if (payload.get("status") != "OK" or payload.get("adjusted") is not True
            or not isinstance(bars, list) or not bars or payload.get("next_url")
            or payload.get("resultsCount") != len(bars)):
        raise ValueError("Incomplete or unadjusted grouped response")
    for item in bars:
        ts = datetime.fromtimestamp(item["t"] / 1000, tz=timezone.utc)
        yield dict(date=day, symbol=item["T"], open=item["o"], high=item["h"], low=item["l"],
                   close=item["c"], volume=item["v"], adjustment="provider_split_adjusted",
                   dollar_volume=item["vw"] * item["v"] if item.get("vw") is not None else None,
                   received=received, source_time=ts.isoformat())


def main():
    import exchange_calendars as xcals

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("--max-requests", type=int, default=1)
    args = parser.parse_args()
    if not 1 <= args.max_requests <= 250:
        parser.error("--max-requests must be in 1..250")
    key = os.environ.get("MASSIVE_API_KEY")
    if not key:
        parser.exit(2, "未配置 MASSIVE_API_KEY，没有发送请求。\n")
    next_request = -inf
    with closing(connect(args.database)) as db:
        pending = sessions(xcals.get_calendar("XNYS"), datetime.now(timezone.utc), args.start.isoformat(),
                           release=time(20, 15))
        checkpoint = {row[0] for row in db.execute("SELECT session FROM completed_batch WHERE provider=?",
                                                  (PROVIDER,))}
        for day in [day for day in reversed(pending) if day not in checkpoint][:args.max_requests]:
            sleep(max(0, next_request - monotonic()))
            next_request = monotonic() + 13
            try:
                payload = request_day(day, key)
                print(day, store(db, PROVIDER, adapt(payload, day, datetime.now(timezone.utc).isoformat()),
                                 complete_on=day), flush=True)
            except HTTPError as exc:
                parser.exit(1, f"{day}: HTTP {exc.code}，已停止本轮并保留之前的检查点。\n")
            except (URLError, ValueError, KeyError, TypeError):
                parser.exit(1, f"{day}: 传输或数据验证失败，已保留之前的检查点。\n")


if __name__ == "__main__":
    main()
