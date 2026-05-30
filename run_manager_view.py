"""Run the P2 restaurant timing-loss manager exports.

Usage:
    ./venv/bin/python run_manager_view.py
    ./venv/bin/python run_manager_view.py --source-start-date 2026-04-01 --source-end-date 2026-05-05
    ./venv/bin/python run_manager_view.py --full-refresh

The script:
1. Connects to Snowflake using snowflake_creds.txt.
2. Runs the SQL model files in order in one Snowflake session.
3. Exports the manager-facing drilldown views to outputs/.
4. Writes outputs/p2_step_timing_loss_metadata.json.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any


PROJECT_DIR = Path(__file__).resolve().parent

# The repo has a local snowflake.py helper. Remove the project directory from
# import lookup before importing snowflake.connector so the package is not
# shadowed by that local file.
sys.path = [
    path
    for path in sys.path
    if path not in ("", str(PROJECT_DIR), os.getcwd())
]

import snowflake.connector  # noqa: E402


SQL_FILES = [
    PROJECT_DIR / "sql/01_base_deliveries.sql",
    PROJECT_DIR / "sql/02_delivery_segments.sql",
    PROJECT_DIR / "sql/03_segment_quality_flags.sql",
    PROJECT_DIR / "sql/04_loss_metrics.sql",
    PROJECT_DIR / "sql/05_summary_queries.sql",
    PROJECT_DIR / "sql/06_manager_drilldowns.sql",
    PROJECT_DIR / "sql/07_workflow_step_definitions.sql",
    PROJECT_DIR / "sql/08_workflow_step_timing_ledger.sql",
    PROJECT_DIR / "sql/09_workflow_step_rollups.sql",
    PROJECT_DIR / "sql/10_workflow_validation_audits.sql",
]

WORKFLOW_TARGET_SQL_FILES = [
    PROJECT_DIR / "sql/07_workflow_step_definitions.sql",
    PROJECT_DIR / "sql/08_workflow_step_timing_ledger.sql",
    PROJECT_DIR / "sql/09_workflow_step_rollups.sql",
    PROJECT_DIR / "sql/10_workflow_validation_audits.sql",
]


DEFAULT_SOURCE_LOOKBACK_DAYS = 90
SOURCE_DATE_FILTER_PLACEHOLDER = "{{ source_date_filter }}"
SOURCE_DATE_FILTER_COLUMN = "d.time_delivery_created_utc"
TRAILING_FIELD_WHITESPACE_RE = re.compile(r"[ \t]+(?=\r?\n|$)")


@dataclass(frozen=True)
class SourceDateWindow:
    start_date: date | None
    end_date: date | None
    lookback_days: int | None
    full_refresh: bool

    @property
    def description(self) -> str:
        if self.full_refresh:
            return "full available warehouse history"
        if self.start_date and self.end_date:
            return (
                f"{SOURCE_DATE_FILTER_COLUMN} from {self.start_date.isoformat()} "
                f"through {self.end_date.isoformat()} UTC"
            )
        if self.start_date:
            return f"{SOURCE_DATE_FILTER_COLUMN} on/after {self.start_date.isoformat()} UTC"
        if self.end_date:
            return f"{SOURCE_DATE_FILTER_COLUMN} on/before {self.end_date.isoformat()} UTC"
        return "no delivery-created UTC date bounds"


MANAGER_TOP10_PRINT_QUERY = """
SELECT
    partner_site_name,
    loading_type_label,
    order_placement_type_candidate,
    delivered_rows,
    ROUND(total_known_mart_eta_loss_minutes, 1) AS total_loss_min,
    ROUND(total_partner_prep_eta_loss_minutes, 1) AS prep_loss_min,
    ROUND(total_load_eta_loss_minutes, 1) AS load_loss_min,
    ROUND(total_preflight_eta_loss_minutes, 1) AS late_launch_loss_min,
    ROUND(total_delivery_eta_loss_minutes, 1) AS delivery_eta_loss_min,
    ROUND(pct_partner_prep_eta_loss * 100, 1) AS prep_loss_pct,
    ROUND(pct_load_eta_loss * 100, 1) AS load_loss_pct,
    ROUND(pct_preflight_eta_loss * 100, 1) AS late_launch_loss_pct,
    ROUND(pct_delivery_eta_loss * 100, 1) AS delivery_eta_loss_pct,
    ROUND(p50_order_to_delivered_minutes, 1) AS p50_order_to_delivered_min,
    ROUND(p90_order_to_delivered_minutes, 1) AS p90_order_to_delivered_min
FROM p2_step_timing_loss_manager_top10
ORDER BY total_known_mart_eta_loss_minutes DESC
"""


def build_export_specs(output_dir: Path, manager_top10_output: Path | None) -> list[dict[str, Path | str]]:
    manager_top10_path = manager_top10_output or output_dir / "p2_step_timing_loss_manager_top10.csv"

    return [
        {
            "view": "p2_step_timing_loss_manager_top10",
            "path": manager_top10_path,
            "query": """
SELECT *
FROM p2_step_timing_loss_manager_top10
ORDER BY total_known_mart_eta_loss_minutes DESC
""",
        },
        {
            "view": "p2_step_timing_loss_top_group_rankings",
            "path": output_dir / "p2_step_timing_loss_top_group_rankings.csv",
            "query": """
SELECT *
FROM p2_step_timing_loss_top_group_rankings
ORDER BY total_known_mart_eta_loss_minutes DESC
""",
        },
        {
            "view": "p2_step_timing_loss_top_group_daily_trend",
            "path": output_dir / "p2_step_timing_loss_top_group_daily_trend.csv",
            "query": """
SELECT *
FROM p2_step_timing_loss_top_group_daily_trend
ORDER BY local_order_date, total_known_mart_eta_loss_minutes DESC
""",
        },
        {
            "view": "p2_step_timing_loss_top_delivery_examples",
            "path": output_dir / "p2_step_timing_loss_top_delivery_examples.csv",
            "query": """
SELECT *
FROM p2_step_timing_loss_top_delivery_examples
ORDER BY partner_site_name, loading_type_label, order_placement_type_candidate, delivery_loss_rank
""",
        },
        {
            "view": "p2_step_timing_loss_delivery_case_file",
            "path": output_dir / "p2_step_timing_loss_delivery_case_file.csv",
            "query": """
SELECT *
FROM p2_step_timing_loss_delivery_case_file
ORDER BY
    local_order_date,
    total_known_mart_eta_loss_minutes DESC,
    partner_site_name,
    loading_type_label,
    order_placement_type_candidate,
    delivery_id
""",
        },
        {
            "view": "p2_fulfillment_operator_lookup",
            "path": output_dir / "p2_fulfillment_operator_lookup.csv",
            "query": """
SELECT *
FROM p2_fulfillment_operator_lookup
ORDER BY full_name NULLS LAST, user_id
""",
        },
        {
            "view": "p2_step_timing_loss_operator_drilldown",
            "path": output_dir / "p2_step_timing_loss_operator_drilldown.csv",
            "query": """
SELECT *
FROM p2_step_timing_loss_operator_drilldown
ORDER BY total_known_mart_eta_loss_minutes DESC, delivered_rows DESC
""",
        },
        {
            "view": "p2_step_timing_loss_coverage_by_partner_site",
            "path": output_dir / "p2_step_timing_loss_coverage_by_partner_site.csv",
            "query": """
SELECT *
FROM p2_step_timing_loss_coverage_by_partner_site
ORDER BY "rows" DESC
""",
        },
        {
            "view": "p2_step_timing_loss_top_site_segment_breakdown",
            "path": output_dir / "p2_step_timing_loss_top_site_segment_breakdown.csv",
            "query": """
SELECT *
FROM p2_step_timing_loss_top_site_segment_breakdown
ORDER BY total_known_mart_eta_loss_minutes DESC
""",
        },
        {
            "view": "p2_workflow_step_timing_group_rollup",
            "path": output_dir / "p2_workflow_step_timing_group_rollup.csv",
            "query": """
SELECT *
FROM p2_workflow_step_timing_group_rollup
ORDER BY known_target_overrun_minutes DESC, delivered_rows DESC
""",
        },
        {
            "view": "p2_workflow_step_timing_step_rollup",
            "path": output_dir / "p2_workflow_step_timing_step_rollup.csv",
            "query": """
SELECT *
FROM p2_workflow_step_timing_step_rollup
ORDER BY known_step_target_overrun_minutes DESC, delivered_rows DESC
""",
        },
        {
            "view": "p2_workflow_step_timing_audit",
            "path": output_dir / "p2_workflow_step_timing_audit.csv",
            "query": """
SELECT *
FROM p2_workflow_step_timing_audit
ORDER BY order_placement_type_candidate, loading_type_label
""",
        },
        {
            "view": "p2_workflow_step_timing_overlap_audit",
            "path": output_dir / "p2_workflow_step_timing_overlap_audit.csv",
            "query": """
SELECT *
FROM p2_workflow_step_timing_overlap_audit
ORDER BY overlap_minutes DESC, partner_site_name, delivery_id
""",
        },
        {
            "view": "p2_workflow_step_timing_overlap_group_rollup",
            "path": output_dir / "p2_workflow_step_timing_overlap_group_rollup.csv",
            "query": """
SELECT *
FROM p2_workflow_step_timing_overlap_group_rollup
ORDER BY total_overlap_minutes DESC, overlap_pair_count DESC
""",
        },
        {
            "view": "p2_workflow_invalid_event_order_examples",
            "path": output_dir / "p2_workflow_invalid_event_order_examples.csv",
            "query": """
SELECT *
FROM p2_workflow_invalid_event_order_examples
ORDER BY invalid_event_order_rank
""",
        },
        {
            "view": "p2_workflow_step_timing_ledger",
            "path": output_dir / "p2_workflow_step_timing_ledger.csv",
            "query": """
SELECT *
FROM p2_workflow_step_timing_ledger
ORDER BY partner_site_name, loading_type_label, order_placement_type_candidate, delivery_id, step_sequence
""",
        },
        {
            "view": "p2_workflow_step_timing_ledger",
            "path": output_dir / "p2_workflow_step_timing_ledger_sample.csv",
            "query": """
SELECT *
FROM p2_workflow_step_timing_ledger
ORDER BY partner_site_name, loading_type_label, order_placement_type_candidate, delivery_id, step_sequence
""",
        },
    ]


def load_snowflake_creds(creds_file: Path) -> dict[str, str]:
    creds: dict[str, str] = {}

    if not creds_file.exists():
        raise FileNotFoundError(f"Credentials file not found: {creds_file}")

    for line_num, raw_line in enumerate(creds_file.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            print(f"Warning: skipping invalid credentials line {line_num}: {line}")
            continue
        key, value = [part.strip() for part in line.split("=", 1)]
        creds[key.upper()] = value

    required = {"ACCOUNT", "USER", "PASSWORD", "WAREHOUSE"}
    missing = required - set(creds)
    if missing:
        raise ValueError(f"Missing required Snowflake credential keys: {sorted(missing)}")

    return creds


def split_sql_statements(sql_text: str) -> list[str]:
    """Split this project's SQL files into statements.

    The project SQL files contain one or more CREATE VIEW statements and no
    string literals with semicolons. This keeps the runner simple and readable.
    """

    return [statement.strip() + ";" for statement in sql_text.split(";") if statement.strip()]


def parse_iso_date(value: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a valid date; use YYYY-MM-DD."
        ) from exc


def default_source_lookback_days() -> int:
    raw_value = os.environ.get("P2_EXPORT_LOOKBACK_DAYS")
    if not raw_value:
        return DEFAULT_SOURCE_LOOKBACK_DAYS
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError("P2_EXPORT_LOOKBACK_DAYS must be an integer.") from exc
    if value <= 0:
        raise ValueError("P2_EXPORT_LOOKBACK_DAYS must be greater than zero.")
    return value


def resolve_source_date_window(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> SourceDateWindow:
    if args.full_refresh:
        if args.source_start_date or args.source_end_date:
            parser.error(
                "--full-refresh cannot be combined with --source-start-date "
                "or --source-end-date."
            )
        return SourceDateWindow(
            start_date=None,
            end_date=None,
            lookback_days=None,
            full_refresh=True,
        )

    if args.source_lookback_days <= 0:
        parser.error("--source-lookback-days must be greater than zero.")

    end_date = args.source_end_date or datetime.now(timezone.utc).date()
    start_date = args.source_start_date
    lookback_days = None
    if start_date is None:
        lookback_days = args.source_lookback_days
        start_date = end_date - timedelta(days=lookback_days - 1)

    if end_date < start_date:
        parser.error("--source-end-date must be on or after --source-start-date.")

    return SourceDateWindow(
        start_date=start_date,
        end_date=end_date,
        lookback_days=lookback_days,
        full_refresh=False,
    )


def build_source_date_filter_sql(source_window: SourceDateWindow) -> str:
    clauses: list[str] = []
    if source_window.start_date:
        clauses.append(
            f"AND {SOURCE_DATE_FILTER_COLUMN} >= "
            f"TO_TIMESTAMP_NTZ('{source_window.start_date.isoformat()}')"
        )
    if source_window.end_date:
        clauses.append(
            f"AND {SOURCE_DATE_FILTER_COLUMN} < "
            f"DATEADD(day, 1, TO_TIMESTAMP_NTZ('{source_window.end_date.isoformat()}'))"
        )
    if not clauses:
        return "-- No delivery-created UTC date filter."
    return "\n      ".join(clauses)


def prepare_sql(sql_text: str, source_date_filter_sql: str) -> str:
    return sql_text.replace(SOURCE_DATE_FILTER_PLACEHOLDER, source_date_filter_sql)


def run_sql_files(
    cur: snowflake.connector.cursor.SnowflakeCursor,
    source_date_filter_sql: str,
) -> None:
    for sql_file in SQL_FILES:
        if not sql_file.exists():
            raise FileNotFoundError(f"SQL file not found: {sql_file}")

        print(f"Running {sql_file.relative_to(PROJECT_DIR)}", flush=True)
        sql_text = prepare_sql(
            sql_file.read_text(encoding="utf-8"),
            source_date_filter_sql,
        )
        for statement in split_sql_statements(sql_text):
            cur.execute(statement)


def fetch_session_context(cur: snowflake.connector.cursor.SnowflakeCursor) -> dict[str, str | None]:
    cur.execute(
        """
SELECT
    CURRENT_DATABASE(),
    CURRENT_SCHEMA(),
    CURRENT_ROLE(),
    CURRENT_WAREHOUSE()
"""
    )
    row = cur.fetchone()
    return {
        "database": row[0],
        "schema": row[1],
        "role": row[2],
        "warehouse": row[3],
    }


def clean_export_text(value: Any) -> Any:
    if isinstance(value, str):
        return TRAILING_FIELD_WHITESPACE_RE.sub("", value)
    return value


def clean_export_frame(df: Any) -> Any:
    for column in df.select_dtypes(include=["object", "string"]).columns:
        df[column] = df[column].map(clean_export_text)
    return df


def export_view(
    cur: snowflake.connector.cursor.SnowflakeCursor,
    view_name: str,
    query: str,
    output_path: Path,
) -> int:
    cur.execute(f"SELECT COUNT(*) FROM {view_name}")
    row_count = int(cur.fetchone()[0])

    cur.execute(query)
    df = cur.fetch_pandas_all()
    df = clean_export_frame(df)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)

    print(f"Wrote {row_count:>5} rows: {output_path}", flush=True)
    return row_count


def fetch_workflow_target_metadata(
    cur: snowflake.connector.cursor.SnowflakeCursor,
    row_counts: dict[str, int],
) -> dict[str, Any]:
    cur.execute(
        """
SELECT
    SUM(known_target_overrun_minutes),
    SUM(high_confidence_known_target_overrun_minutes)
FROM p2_workflow_step_timing_group_rollup
"""
    )
    overrun_row = cur.fetchone()

    cur.execute(
        """
SELECT
    COALESCE(SUM(total_overlap_minutes), 0),
    COALESCE(SUM(high_confidence_overlap_minutes), 0)
FROM p2_workflow_step_timing_overlap_group_rollup
"""
    )
    overlap_row = cur.fetchone()

    return {
        "workflow_target_sql_files_run": [
            str(path.relative_to(PROJECT_DIR)) for path in WORKFLOW_TARGET_SQL_FILES
        ],
        "workflow_target_group_rollup_rows": row_counts.get(
            "p2_workflow_step_timing_group_rollup"
        ),
        "workflow_target_step_rollup_rows": row_counts.get(
            "p2_workflow_step_timing_step_rollup"
        ),
        "workflow_target_audit_rows": row_counts.get("p2_workflow_step_timing_audit"),
        "workflow_target_overlap_audit_rows": row_counts.get(
            "p2_workflow_step_timing_overlap_audit"
        ),
        "workflow_target_overlap_group_rollup_rows": row_counts.get(
            "p2_workflow_step_timing_overlap_group_rollup"
        ),
        "workflow_invalid_event_order_examples_rows": row_counts.get(
            "p2_workflow_invalid_event_order_examples"
        ),
        "workflow_target_known_overrun_minutes": float(overrun_row[0] or 0),
        "workflow_target_high_confidence_known_overrun_minutes": float(
            overrun_row[1] or 0
        ),
        "workflow_target_overlap_minutes": float(overlap_row[0] or 0),
        "workflow_target_high_confidence_overlap_minutes": float(overlap_row[1] or 0),
    }


def write_metadata(
    metadata_path: Path,
    row_counts: dict[str, int],
    session_context: dict[str, str | None],
    workflow_target_metadata: dict[str, Any],
    source_window: SourceDateWindow,
    source_date_filter_sql: str,
) -> None:
    metadata: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source_date_filter": source_window.description,
        "source_date_filter_sql": source_date_filter_sql.strip(),
        "source_date_window": {
            "column": SOURCE_DATE_FILTER_COLUMN,
            "start_date_utc": source_window.start_date.isoformat()
            if source_window.start_date
            else None,
            "end_date_utc": source_window.end_date.isoformat()
            if source_window.end_date
            else None,
            "lookback_days": source_window.lookback_days,
            "full_refresh": source_window.full_refresh,
        },
        "sql_files_run": [str(path.relative_to(PROJECT_DIR)) for path in SQL_FILES],
        "row_counts": row_counts,
        "snowflake": session_context,
        "note": (
            "Outputs are exploratory opportunity rankings for manager triage "
            "and are not causal attribution."
        ),
    }
    metadata.update(workflow_target_metadata)

    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(f"Wrote metadata: {metadata_path}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the P2 timing-loss manager exports."
    )
    parser.add_argument(
        "--creds",
        default=PROJECT_DIR / "snowflake_creds.txt",
        type=Path,
        help="Path to snowflake_creds.txt.",
    )
    parser.add_argument(
        "--output",
        default=None,
        type=Path,
        help="Optional CSV path override for the manager top 10 output.",
    )
    parser.add_argument(
        "--output-dir",
        default=PROJECT_DIR / "outputs",
        type=Path,
        help="Directory for the manager export CSV and metadata files.",
    )
    parser.add_argument(
        "--source-start-date",
        default=os.environ.get("P2_EXPORT_START_DATE"),
        type=parse_iso_date,
        help=(
            "Inclusive UTC date for d.time_delivery_created_utc. "
            "Defaults to a rolling lookback window."
        ),
    )
    parser.add_argument(
        "--source-end-date",
        default=os.environ.get("P2_EXPORT_END_DATE"),
        type=parse_iso_date,
        help=(
            "Inclusive UTC date for d.time_delivery_created_utc. "
            "Defaults to today's UTC date."
        ),
    )
    parser.add_argument(
        "--source-lookback-days",
        default=default_source_lookback_days(),
        type=int,
        help=(
            "Rolling UTC delivery-created window to export when no start date is supplied. "
            f"Defaults to {DEFAULT_SOURCE_LOOKBACK_DAYS}; can also be set with "
            "P2_EXPORT_LOOKBACK_DAYS."
        ),
    )
    parser.add_argument(
        "--full-refresh",
        action="store_true",
        help=(
            "Export all available warehouse history with no delivery-created "
            "UTC date bounds."
        ),
    )
    args = parser.parse_args()

    creds = load_snowflake_creds(args.creds)
    export_specs = build_export_specs(args.output_dir, args.output)
    source_window = resolve_source_date_window(args, parser)
    source_date_filter_sql = build_source_date_filter_sql(source_window)

    print(f"Source date window: {source_window.description}", flush=True)
    print("Connecting to Snowflake...", flush=True)
    conn = snowflake.connector.connect(
        user=creds["USER"],
        password=creds["PASSWORD"],
        account=creds["ACCOUNT"],
        warehouse=creds["WAREHOUSE"],
        database="BIZ",
        schema="DBT",
        role="ZIPLINE_READ_ONLY",
        login_timeout=30,
    )

    try:
        cur = conn.cursor()
        print("Connected to Snowflake.", flush=True)
        run_sql_files(cur, source_date_filter_sql)

        print()
        print("Exporting manager outputs", flush=True)
        row_counts: dict[str, int] = {}
        for spec in export_specs:
            row_counts[str(spec["view"])] = export_view(
                cur=cur,
                view_name=str(spec["view"]),
                query=str(spec["query"]),
                output_path=Path(spec["path"]),
            )
        print()

        cur.execute(MANAGER_TOP10_PRINT_QUERY)
        df = cur.fetch_pandas_all()

        print("Manager top 10:", flush=True)
        print(df.to_string(index=False), flush=True)
        print()

        session_context = fetch_session_context(cur)
        workflow_target_metadata = fetch_workflow_target_metadata(cur, row_counts)
        write_metadata(
            args.output_dir / "p2_step_timing_loss_metadata.json",
            row_counts,
            session_context,
            workflow_target_metadata,
            source_window,
            source_date_filter_sql,
        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
