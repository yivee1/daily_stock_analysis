"""Export a private trade ledger only when the frozen Phase 5 books reproduce."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .cross_section import run


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("frozen_backtest", type=Path)
    parser.add_argument("output", type=Path, help="Private output JSONL file")
    args=parser.parse_args()
    os.umask(0o077)
    frozen=json.loads(args.frozen_backtest.read_text(encoding="utf-8"))
    with TemporaryDirectory(dir=args.output.parent) as folder:
        work=Path(folder)
        ledger=work/"ledger.jsonl"
        with ledger.open("w", encoding="utf-8") as stream:
            def collect(method,row):
                stream.write(json.dumps(dict(method=method,**row), allow_nan=False)+"\n")
            run(args.database,work/"results",collect)
        reproduced=json.loads((work/"results/CROSS_SECTIONAL_BACKTEST.json").read_text(encoding="utf-8"))
        if frozen["data_hash"]!=reproduced["data_hash"] or frozen["books"]!=reproduced["books"]:
            parser.exit(1,"Frozen inputs or results differ; audit was not published.\n")
        os.link(ledger,args.output)
    print("Frozen validation and test books reproduced exactly")


if __name__=="__main__":
    main()
