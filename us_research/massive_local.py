"""Mac-local entry point for private Massive downloads and daily research."""
import argparse
import fcntl
import os
import re
import stat
import subprocess
import sys
from contextlib import closing
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from daily_store import connect, sessions
from massive_daily import PROVIDER


def private_key(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd,"r",encoding="utf-8") as file:
        st = os.fstat(file.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise ValueError("Credential file must be owned by the user and private")
        value=file.read(1025).strip()
    if len(value)==64 and value[:32]==value[32:]:
        value=value[:32]
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,256}",value):
        raise ValueError("Credential file does not contain a single API token")
    return value


def main():
    import certifi
    import exchange_calendars as xcals

    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path,help="Existing private runtime directory containing daily.sqlite")
    parser.add_argument("--key-file",type=Path,default=Path.home()/".config/massive/api_key")
    parser.add_argument("--sessions",type=int,default=1)
    parser.add_argument("--health-only",action="store_true")
    args=parser.parse_args()
    if not 1<=args.sessions<=500:
        parser.error("sessions must be in 1..500 under the documented Basic history window")
    os.umask(0o077)
    root=args.root.resolve()
    if not root.is_dir():
        parser.error("runtime directory must exist")
    with (root/"ingestion.lock").open("a") as guard:
        try:
            fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            print("ingestion already active",flush=True)
            return
        now=datetime.now(timezone.utc)
        cal=xcals.get_calendar("XNYS")
        today=now.astimezone(cal.tz).date()
        first=today.replace(year=today.year-2,day=28 if today.month==2 and today.day==29 else today.day)
        requested=sessions(cal,now,first.isoformat(),release=time(20,15))[-args.sessions:]
        if not requested:
            return
        database=root/"daily.sqlite"
        with closing(connect(database)) as db:
            done={row[0] for row in db.execute("SELECT session FROM completed_batch WHERE provider=?",(PROVIDER,))}
        print(f"health at {now.isoformat()}: {len(done)} checkpoints, requested cutoff {requested[-1]}",flush=True)
        if args.health_only:
            return
        here=Path(__file__).resolve().parent
        pending=set(requested)-done
        if pending:
            try:
                key=private_key(args.key_file)
            except (OSError,ValueError):
                parser.error("missing or invalid private Massive credential file")
            env=dict(os.environ, MASSIVE_API_KEY=key, SSL_CERT_FILE=certifi.where())
            subprocess.run([sys.executable,str(here/"massive_daily.py"),str(database),min(requested),
                            "--max-requests",str(min(250,len(pending)+10)),
                            "--attempt-log",str(root/"attempts.jsonl")],env=env,check=True)
        if args.sessions!=1:
            return
        target=root/"reports"/requested[-1]
        if (target/"LATEST_MARKET_RESEARCH.json").exists():
            return
        directory=root/"directory.csv"
        subprocess.run([sys.executable,str(here/"universe.py"),str(root/"universe.sqlite"),str(directory)],env=dict(os.environ, SSL_CERT_FILE=certifi.where()),check=True)
        with closing(connect(database)) as db:
            count=db.execute("SELECT count(*) FROM completed_batch WHERE provider=?",(PROVIDER,)).fetchone()[0]
        if count<21:
            print("insufficient daily checkpoints for research",flush=True)
            return
        subprocess.run([sys.executable,str(here/"daily_research.py"),str(database),str(directory),
                        str(target),"--shadow-dir",str(root/"shadow")],check=True)


if __name__=="__main__":
    main()
