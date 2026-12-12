"""Command-line 'API' of the Collections app. Prints one JSON object.

    python -m collections_app.cli dashboard --date 2026-12-05
    python -m collections_app.cli payments-on --date 2026-12-02
    python -m collections_app.cli can-call --time 19:30
"""
import argparse
import json

from collections_app.dashboard import total_collected
from collections_app.dialer import can_call
from collections_app.payments import payments_on


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="collections_app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("dashboard").add_argument("--date", required=True)
    sub.add_parser("payments-on").add_argument("--date", required=True)
    sub.add_parser("can-call").add_argument("--time", required=True)
    args = parser.parse_args(argv)

    if args.command == "dashboard":
        out = total_collected(args.date)
    elif args.command == "payments-on":
        out = {"date": args.date, "payments": payments_on(args.date)}
    else:
        out = can_call(args.time)
    print(json.dumps(out))


if __name__ == "__main__":
    main()
