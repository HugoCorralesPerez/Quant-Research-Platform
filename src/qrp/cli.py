"""Command line interface."""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from collections.abc import Sequence
from pathlib import Path
from threading import Timer

from pydantic import ValidationError

from qrp import __version__
from qrp.core.errors import QRPError


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from qrp.config import get_settings

    host, port = args.host or get_settings().host, args.port or get_settings().port
    if host not in {"127.0.0.1", "localhost", "::1"}:
        print(
            "Warning: the platform has no user accounts and can run Python code. Expose it only on a network you trust.",
            file=sys.stderr,
        )
    url = f"http://{host}:{port}"
    print(f"Quant Research Platform {__version__} on {url} (Ctrl+C to stop)")
    if args.open:
        Timer(1.5, webbrowser.open, [url]).start()
    uvicorn.run(
        "qrp.api.app:create_app",
        factory=True,
        host=host,
        port=port,
        reload=args.reload,
        log_level="warning",
    )
    return 0


def _seed(_: argparse.Namespace) -> int:
    from qrp.services import get_services

    new = get_services().seed()
    print(f"{new} new datasets registered.")
    return 0


def _datasets(_: argparse.Namespace) -> int:
    from qrp.services import get_services

    for d in get_services().catalog.list_datasets():
        print(
            f"{d['version_id']:>4}  {d['symbol']:<10} {d['frequency']:<4} {d['origin']:<10} {d['quality']['status']:<5} {d['rows']:>7,}  {d['start'][:10]} to {d['end'][:10]}  {d['source']}"
        )
    return 0


def _study(args: argparse.Namespace) -> int:
    from qrp.research.study import run_study
    from qrp.services import DEMO_FILE, get_services

    s = get_services()
    s.seed()
    config = s.study_from_file(args.file or DEMO_FILE)
    out = run_study(
        s.catalog,
        s.experiments,
        s.investigations,
        s.reports,
        config,
        lambda text: print(f"- {text}"),
    )
    print(f"\n{out['results']}\n\nVerdict: {out['verdict']}")
    for c in out["criteria"]:
        print(f"  [{'x' if c['met'] else ' '}] {c['label']}: {c['detail']}")
    print("\nFiles:")
    for fmt in ("html", "pdf", "xlsx", "json"):
        print(f"  {s.reports.path(out['report_id'], fmt)}")
    return 0


def _run(args: argparse.Namespace) -> int:
    from qrp.services import get_services

    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    s = get_services()
    if args.save:
        item = s.experiments.save(args.kind, config, name=args.save)
        print(f"Saved as experiment {item['id']}")
        metrics = item["metrics"]
    else:
        _, _, metrics = s.experiments.run(args.kind, config)
    print(json.dumps(metrics, indent=2))
    return 0


def _reproduce(args: argparse.Namespace) -> int:
    from qrp.services import get_services

    out = get_services().experiments.reproduce(args.id)
    print(json.dumps(out, indent=2))
    return 0 if out["identical"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="qrp", description="Quant Research Platform")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("serve", help="start the application")
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.add_argument("--open", action="store_true", help="open the browser")
    p.add_argument("--reload", action="store_true", help="restart when the code changes")
    p.set_defaults(run=_serve)

    sub.add_parser("seed", help="register the bundled datasets").set_defaults(run=_seed)
    sub.add_parser("datasets", help="list the datasets").set_defaults(run=_datasets)

    p = sub.add_parser("demo", help="run the EUR/USD moving-average study from data to report")
    p.set_defaults(run=_study, file=None)
    p = sub.add_parser("study", help="run a study described in a JSON file")
    p.add_argument("file", type=Path)
    p.set_defaults(run=_study)

    p = sub.add_parser("run", help="run one analysis from a JSON configuration")
    p.add_argument("kind")
    p.add_argument("config")
    p.add_argument("--save", metavar="NAME", help="record it as an experiment")
    p.set_defaults(run=_run)

    p = sub.add_parser("reproduce", help="run a saved experiment again and compare the result")
    p.add_argument("id", type=int)
    p.set_defaults(run=_reproduce)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.run(args))
    except ValidationError as exc:
        print(
            "\n".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()),
            file=sys.stderr,
        )
    except (QRPError, OSError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
