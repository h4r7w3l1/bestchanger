import sys

from scanner.config import write_env
from scanner.pipeline import STAGES


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    command = argv[0] if argv else "all"
    known = ("env", "migrate", *STAGES)
    if command not in known or len(argv) > 1:
        print(f"usage: python -m scanner [{' | '.join(known)}]", file=sys.stderr)
        return 2

    if command == "env":
        ok, report = write_env()
        print("updated .env")
        for line in report:
            print(line)
        return 0 if ok else 1

    from scanner.migrate import migrate
    from scanner.pipeline import ScanBusy, run_stages

    if command == "migrate":
        migrate()
        print("schema applied")
        return 0

    migrate()
    try:
        results = run_stages(command, float("inf"))
    except ScanBusy:
        print("scan already running", file=sys.stderr)
        return 1
    print(results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
