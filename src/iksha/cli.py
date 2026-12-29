"""
Command-line interface for IKSHA.

The CLI only wires configuration, analysis and reporting together. It
performs no analysis of its own and never writes into the scanned
project.

Exit codes:
    0  no finding at or above the severity threshold
    1  at least one finding at or above the threshold
    2  usage error (for example the path is not a directory)
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from iksha.analysis.factory import create_analysis_pipeline
from iksha.config.loader import load_config
from iksha.domain.states import Severity
from iksha.inventory.project_inventory import ProjectInventory
from iksha.report.json_report import render_json
from iksha.report.text_report import render_text

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2

_SEVERITY_NAMES = [severity.name.lower() for severity in Severity]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="iksha",
        description="Evidence-based static analysis for web projects.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    scan = commands.add_parser(
        "scan",
        help="analyze a project and report findings",
    )
    scan.add_argument("path", help="project directory to analyze")
    scan.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="output format (default: text)",
    )
    scan.add_argument(
        "--entry-point",
        action="append",
        default=[],
        metavar="FILE",
        help="project-relative entry point; repeat for several "
        "(overrides the config file)",
    )
    scan.add_argument(
        "--fail-on",
        choices=_SEVERITY_NAMES,
        help="exit with code 1 when a finding is at least this severe "
        "(overrides severityThresholdForExitCode)",
    )
    scan.add_argument(
        "--all",
        action="store_true",
        dest="show_all",
        help="in text output, list every unused selector "
        "(default: the first few per file)",
    )
    scan.add_argument(
        "--explain",
        action="store_true",
        help="in text output, print the full explanation of each finding",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the process exit code."""

    args = build_parser().parse_args(argv)

    root = Path(args.path).expanduser()

    if not root.is_dir():
        print(
            f"iksha: error: {args.path} is not a directory",
            file=sys.stderr,
        )
        return EXIT_USAGE

    overrides: dict[str, Any] = {}

    if args.entry_point:
        overrides["entryPoints"] = list(args.entry_point)

    if args.fail_on:
        overrides["severityThresholdForExitCode"] = args.fail_on

    loaded = load_config(root, cli_overrides=overrides or None)
    project = ProjectInventory(root, config=loaded.config).scan()
    result = create_analysis_pipeline(
        project,
        config=loaded.config,
        config_diagnostics=loaded.diagnostics,
    ).run()

    if args.format == "json":
        print(render_json(result, project))
    else:
        sys.stdout.write(
            render_text(
                result,
                project,
                explain=args.explain,
                show_all=args.show_all,
            )
        )

    return _exit_code(
        result.findings,
        loaded.config.severity_threshold_for_exit_code,
    )


def _exit_code(findings, threshold: Severity) -> int:
    # Severity is declared from most to least severe, so a lower
    # index means a more severe finding.
    order = list(Severity)
    limit = order.index(threshold)

    if any(order.index(finding.severity) <= limit for finding in findings):
        return EXIT_FINDINGS

    return EXIT_OK
