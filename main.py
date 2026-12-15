import uuid
import time
import csv
from datetime import date
from pathlib import Path
from typing import List, Dict, Any, Optional

import typer
import httpx
import boto3
import psycopg2
import psycopg2.extras
import pandas as pd
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.layout import Layout
from rich.live import Live
from rich.text import Text
from rich.prompt import Prompt, IntPrompt, Confirm
from rich import box
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn

from config import settings, config

console = Console()

SCENARIOS = [
    "base", "parallel_up", "parallel_down",
    "steepener", "flattener", "short_up", "short_down",
]

STATE_STYLE = {
    "waiting": "yellow", "preparing": "blue", "running": "cyan bold",
    "succeeded": "green bold", "failed": "red bold", "canceled": "magenta",
}

TARGET_COLUMNS = [
    "report_dttm", "discriminator", "deal_id", "currency_id", "start_principal_amt",
    "current_principal_amt", "deal_dttm", "maturity_dttm", "rate_type_cd", "interest_rate",
    "base_indicator_rate", "base_indicator", "interest_payment_rule_start_dttm",
    "interest_payment_rule_period_cd", "interest_payment_rule_day_num", "day_convention_cd",
    "regular_payment_rule_start_dttm", "regular_payment_rule_period_cd", "regular_payment_rule_day_num",
    "repricing_rule_start_dttm", "repricing_rule_period_cd", "repricing_rule_day_num",
    "accrued_interest", "product", "behavior_model_cd", "interest_payment", "principal_payment",
    "repricing_dttm_schedule", "repricing_dttm_rate_schedule", "repricing_dttm_rate_schedule_fixed",
    "cap_limit_interest_rate", "floor_limit_interest_rate", "sub_rate_type_cd", "sub_interest_rate",
    "sub_float_indicator", "sub_payment_rule_period_cd", "sub_payment_rule_day_num",
    "sub_payment_rule_start_dttm", "sub_repricing_rule_start_dttm", "sub_repricing_rule_period_cd",
    "sub_repricing_rule_day_num", "sub_cap_limit_interest_rate", "sub_floor_limit_interest_rate",
    "sub_coeff_index", "deal_report_dttm", "sub_repricing_rule_first_event_flg",
    "indicator_lag_cd", "sub_indicator_lag_cd"
]

GARBAGE_COLUMNS = {
    "active/passive", "H", "I", "report_dtm", "start_date", "end_date",
    "month_to_pay", "month_ago", "all_month", "Столбец1", "ЭСК", "pv_base", "pv_stress",
    "payment_type", "was_principal_amt", "payment_date", "day_diff", "interest_rate_date",
    "interest_payment_rule_day_num", "regular_payment_rule_day_num", "month", "month_num", "col_day_in_year",
    "df_base", "df_stress", "buck", "currancy", "payment"
}

DATE_COLUMNS = [
    "report_dttm", "deal_dttm", "maturity_dttm",
    "interest_payment_rule_start_dttm", "regular_payment_rule_start_dttm",
    "repricing_rule_start_dttm", "deal_report_dttm",
    "sub_payment_rule_start_dttm", "sub_repricing_rule_start_dttm"
]

LIST_DATE_COLUMNS = ["interest_payment", "repricing_dttm_schedule"]
LIST_PAIR_COLUMNS = ["principal_payment", "repricing_dttm_rate_schedule", "repricing_dttm_rate_schedule_fixed"]
INT_COLUMNS = [
    "deal_id", "interest_payment_rule_day_num", "regular_payment_rule_day_num",
    "repricing_rule_day_num", "sub_payment_rule_day_num", "sub_repricing_rule_day_num",
    "sub_repricing_rule_first_event_flg"
]

PIPELINE_STAGES = ["waiting", "preparing", "running", "succeeded"]
PIPELINE_LABELS = ["Waiting", "Preparing", "Running", "Done"]

EXPORT_CHUNK_SIZE = 50_000
EXCEL_ROW_LIMIT = 500_000


def get_connection():
    return psycopg2.connect(
        host=config.pg_host,
        port=config.pg_port,
        user=config.pg_user,
        password=config.pg_password,
        database=config.pg_database,
    )


def get_runs(limit: int = 50) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT id, snapshot_id, body, updated_at
                FROM cp_runs ORDER BY updated_at DESC LIMIT %s
            """, (limit,))
            rows = cur.fetchall()
            result = []
            for r in rows:
                body = r['body']
                result.append({
                    'id': str(r['id']),
                    'snapshot_id': r['snapshot_id'],
                    'state': body.get('state', 'unknown'),
                    'total_deals': body.get('total_deals'),
                    'total_batches': body.get('total_batches'),
                    'results_ready': body.get('results_ready', False),
                    'updated_at': r['updated_at'],
                })
            return result


def get_run(run_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT id, snapshot_id, body, updated_at FROM cp_runs WHERE id = %s", (run_id,))
            row = cur.fetchone()
            if not row:
                return None
            return {'id': str(row['id']), 'snapshot_id': row['snapshot_id'], 'body': row['body'], 'updated_at': row['updated_at']}


def get_batches(run_id: str) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT id, seq, body FROM cp_batches WHERE run_id = %s ORDER BY seq", (run_id,))
            result = []
            for r in cur.fetchall():
                body = r['body']
                result.append({
                    'id': str(r['id']), 'seq': r['seq'],
                    'stage': body.get('stage', ''),
                    'deal_count': body.get('deal_count', 0),
                    'first_row_group': body.get('first_row_group', 0),
                    'row_group_count': body.get('row_group_count', 0),
                })
            return result


def get_tasks(run_id: str) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT id, state, processed_deals, payload, available_at
                FROM cp_tasks WHERE run_id = %s ORDER BY available_at
            """, (run_id,))
            result = []
            for r in cur.fetchall():
                payload = r['payload']
                result.append({
                    'id': str(r['id']), 'state': r['state'],
                    'processed_deals': r['processed_deals'] or 0,
                    'deal_count': payload.get('deal_count', 0) if payload else 0,
                })
            return result


def get_progress(run_id: str) -> Dict[str, int]:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT jsonb_build_object(
                    'inflight', COALESCE((SELECT SUM(processed_deals) FROM cp_tasks WHERE run_id=%(rid)s AND state='sent'),0),
                    'committed', COALESCE((SELECT SUM(deal_count) FROM worker_results.completed_attempts WHERE run_id=%(rid)s),0),
                    'cf', COALESCE((SELECT SUM(cashflow_count) FROM worker_results.completed_attempts WHERE run_id=%(rid)s),0),
                    'pv', COALESCE((SELECT SUM(pv_count) FROM worker_results.completed_attempts WHERE run_id=%(rid)s),0)
                ) AS progress
            """, {"rid": run_id})
            row = cur.fetchone()
            return row["progress"] if row else {}


def get_deal_ids(run_id: str) -> List[int]:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT DISTINCT deal_id FROM worker_results.cashflow WHERE run_id=%s ORDER BY deal_id", (run_id,))
            return [r[0] for r in cur.fetchall()]


def get_deal_cashflow(run_id: str, deal_id: int) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT deal_id, flow_seq, payment_date, flow_type, amount, balance_after, accrual_days
                FROM worker_results.cashflow WHERE run_id=%s AND deal_id=%s ORDER BY flow_seq
            """, (run_id, deal_id))
            return cur.fetchall()


def get_deal_pv(run_id: str, deal_id: int) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT p.deal_id, p.flow_seq, c.payment_date, c.flow_type, c.amount, p.scenario_code, p.pv_amount
                FROM worker_results.pv p
                JOIN worker_results.cashflow c ON c.run_id=p.run_id AND c.batch_id=p.batch_id AND c.task_id=p.task_id AND c.deal_id=p.deal_id AND c.flow_seq=p.flow_seq
                WHERE p.run_id=%s AND p.deal_id=%s ORDER BY p.flow_seq, p.scenario_code
            """, (run_id, deal_id))
            return cur.fetchall()


def count_cashflow_rows(run_id: str) -> int:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM worker_results.cashflow WHERE run_id=%s", (run_id,))
            return cur.fetchone()[0]


def count_pv_rows(run_id: str) -> int:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM worker_results.pv WHERE run_id=%s", (run_id,))
            return cur.fetchone()[0]


def _is_empty(val: Any) -> bool:
    if val is None or pd.isna(val):
        return True
    s = str(val).strip()
    return s == "" or s.lower() in ("nan", "none", "nat")


def _parse_date(val: Any) -> str:
    if _is_empty(val):
        return ""
    dt = pd.to_datetime(str(val).strip(), dayfirst=True, errors="coerce")
    return "" if pd.isna(dt) else dt.strftime("%Y-%m-%d")


def _parse_date_list(val: Any) -> str:
    if _is_empty(val):
        return ""
    parts = str(val).strip().split()
    parsed = [_parse_date(p) for p in parts]
    return " ".join(p for p in parsed if p)


def _parse_pair_list(val: Any) -> str:
    if _is_empty(val):
        return ""
    result = []
    for p in str(val).strip().split():
        if "," in p:
            d, amount = p.split(",", 1)
            d = _parse_date(d)
            if d:
                result.append(f"{d},{amount.strip()}")
    return " ".join(result)


def _format_int(val: Any) -> str:
    if _is_empty(val):
        return ""
    try:
        f = float(val)
        return str(int(f)) if f == int(f) else str(f)
    except (ValueError, TypeError):
        return str(val).strip()


def prepare_deals_file(input_path: Path, output_path: Path) -> Path:
    console.print(f"[bold blue]Reading file:[/bold blue] {input_path}")

    if input_path.suffix.lower() == '.csv':
        try:
            df = pd.read_csv(input_path, sep=None, engine='python')
        except Exception as e:
            raise RuntimeError(f"CSV read error: {e}")
    else:
        try:
            df = pd.read_excel(input_path, sheet_name=0)
        except Exception as e:
            raise RuntimeError(f"Excel read error: {e}")

    console.print(f"  Rows: {len(df)}, Columns: {len(df.columns)}")
    df.columns = [str(c).strip() for c in df.columns]

    drop_cols = [c for c in df.columns if c in GARBAGE_COLUMNS or str(c).startswith("Unnamed")]
    if drop_cols:
        console.print(f"  [dim]Dropped {len(drop_cols)} junk columns[/dim]")
        df = df.drop(columns=drop_cols, errors="ignore")

    if df.columns.duplicated().any():
        df = df.loc[:, ~df.columns.duplicated()]

    for col in TARGET_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    df = df[TARGET_COLUMNS].copy()

    for col in DATE_COLUMNS:
        df[col] = df[col].map(_parse_date)
    for col in LIST_DATE_COLUMNS:
        df[col] = df[col].map(_parse_date_list)
    for col in LIST_PAIR_COLUMNS:
        df[col] = df[col].map(_parse_pair_list)
    for col in INT_COLUMNS:
        df[col] = df[col].map(_format_int)

    df = df.fillna("")
    df = df[TARGET_COLUMNS]
    df.to_csv(output_path, index=False, sep=";", encoding="utf-8")
    console.print(f"[green]Prepared: {output_path} ({output_path.stat().st_size / 1024:.1f} KiB)[/green]")
    return output_path


def get_s3_client():
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
    )


def upload_to_s3(file_path: Path, source: str = "cli_client") -> str:
    snapshot_id = str(uuid.uuid4())
    ingest_date = date.today().isoformat()
    prepared_file_path = file_path.with_name(f"{file_path.stem}_ready.csv")

    console.print("\n[bold blue]Step 1: Data preparation[/bold blue]")
    try:
        actual_prepared_path = prepare_deals_file(input_path=file_path, output_path=prepared_file_path)
    except Exception as e:
        console.print(f"[bold red]Preparation error: {e}[/bold red]")
        raise

    filename = actual_prepared_path.name
    s3_key = f"source={source}/ingest_date={ingest_date}/snapshot_id={snapshot_id}/{filename}"

    console.print(f"\n[bold blue]Parameters:[/bold blue]")
    console.print(f"  Snapshot ID: [cyan]{snapshot_id}[/cyan]")
    console.print(f"  S3 Key: [cyan]{s3_key}[/cyan]")

    console.print("\n[bold blue]Step 2: Register in Control Plane[/bold blue]")
    try:
        with httpx.Client(timeout=10.0) as client:
            response = client.post(f"{settings.control_plane_url}/v1/runs", json={"snapshot_id": snapshot_id})
            response.raise_for_status()
            console.print("  [green]Registered[/green]")
    except Exception as e:
        console.print(f"  [yellow]Registration failed: {e}[/yellow]")

    console.print("\n[bold blue]Step 3: Upload to S3[/bold blue]")
    s3_client = get_s3_client()
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), transient=True) as progress:
        task = progress.add_task("Uploading...", total=None)
        try:
            s3_client.upload_file(str(actual_prepared_path), settings.s3_raw_bucket, s3_key)
            progress.update(task, description="Upload complete")
        except Exception as e:
            console.print(f"[bold red]Upload error: {e}[/bold red]")
            raise

    console.print(f"\n[bold green]Done. Snapshot ID: [cyan]{snapshot_id}[/cyan][/bold green]")
    return snapshot_id


def upload_csv_to_s3(csv_path: Path, source: str = "cli_client") -> str:
    snapshot_id = str(uuid.uuid4())
    ingest_date = date.today().isoformat()
    filename = csv_path.name
    s3_key = f"source={source}/ingest_date={ingest_date}/snapshot_id={snapshot_id}/{filename}"

    console.print(f"\n[bold blue]Parameters:[/bold blue]")
    console.print(f"  Snapshot ID: [cyan]{snapshot_id}[/cyan]")
    console.print(f"  S3 Key: [cyan]{s3_key}[/cyan]")

    console.print("\n[bold blue]Register in Control Plane[/bold blue]")
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(f"{settings.control_plane_url}/v1/runs", json={"snapshot_id": snapshot_id})
            resp.raise_for_status()
            console.print("  [green]Registered[/green]")
    except Exception as e:
        console.print(f"  [yellow]Registration failed: {e}[/yellow]")

    console.print("\n[bold blue]Upload to S3[/bold blue]")
    file_size_mb = csv_path.stat().st_size / (1024 * 1024)
    console.print(f"  File size: {file_size_mb:.1f} MB")

    s3_client = get_s3_client()
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), transient=True) as progress:
        task = progress.add_task("Uploading...", total=None)
        try:
            s3_client.upload_file(str(csv_path), settings.s3_raw_bucket, s3_key)
            progress.update(task, description="Upload complete")
        except Exception as e:
            console.print(f"[bold red]Upload error: {e}[/bold red]")
            raise

    console.print(f"\n[bold green]Uploaded. Snapshot ID: [cyan]{snapshot_id}[/cyan][/bold green]")
    return snapshot_id


def _render_pipeline(state: str) -> Text:
    text = Text()
    current_idx = PIPELINE_STAGES.index(state) if state in PIPELINE_STAGES else -1
    failed = state == "failed"
    for i, (stage, label) in enumerate(zip(PIPELINE_STAGES, PIPELINE_LABELS)):
        if i > 0:
            text.append("  ->  ", style="dim")
        if state == "canceled":
            text.append(f"[{label}]", style="dim strike")
        elif failed and stage == "running":
            text.append(f"[x {label}]", style="red bold")
        elif i < current_idx:
            text.append(f"[v {label}]", style="green")
        elif i == current_idx:
            text.append(f"[> {label}]", style="cyan bold")
        else:
            text.append(f"[{label}]", style="dim")
    return text


def render_run_screen(run_id: str) -> Layout:
    run = get_run(run_id)
    if not run:
        layout = Layout()
        layout.update(Panel(f"[red]Run {run_id} not found[/red]"))
        return layout

    body = run["body"]
    state = body.get("state", "unknown")
    total_deals = body.get("total_deals") or 0
    total_batches = body.get("total_batches") or 0
    results_ready = body.get("results_ready", False)

    progress = get_progress(run_id)
    inflight = progress.get("inflight", 0)
    committed = progress.get("committed", 0)
    cf_rows = progress.get("cf", 0)
    pv_rows = progress.get("pv", 0)

    layout = Layout()
    layout.split_column(
        Layout(name="header", size=5),
        Layout(name="stats", size=8),
        Layout(name="batches", ratio=2),
        Layout(name="tasks", ratio=1),
    )

    pipeline = _render_pipeline(state)
    header_text = Text.assemble(
        ("Snapshot: ", "bold"), (run["snapshot_id"], "cyan"), "\n",
        ("State: ", "bold"), (state, STATE_STYLE.get(state, "white")), "\n",
    )
    header_text.append(pipeline)
    layout["header"].update(Panel(header_text, box=box.ROUNDED))

    pct = (committed / total_deals * 100) if total_deals else 0
    bar_len = 40
    filled = int(bar_len * pct / 100)
    bar = "#" * filled + "-" * (bar_len - filled)

    stats_text = (
        f"[bold]Progress:[/bold] [{pct:5.1f}%] {bar}\n"
        f"[bold]Total deals:[/bold] {total_deals}   [bold]Batches:[/bold] {total_batches}\n"
        f"[green]Committed:[/green] {committed} deals   [cyan]In-flight:[/cyan] {inflight} deals\n"
        f"[bold]Cashflow rows:[/bold] {cf_rows:,}   [bold]PV rows:[/bold] {pv_rows:,}\n"
        f"[bold]Results ready:[/bold] {'YES' if results_ready else 'NO'}"
    )
    layout["stats"].update(Panel(stats_text, title="Progress", box=box.ROUNDED))

    batches = get_batches(run_id)
    bt = Table(title=f"Batches ({len(batches)})", box=box.SIMPLE_HEAVY, expand=True)
    bt.add_column("Seq", style="cyan", justify="right", width=5)
    bt.add_column("Stage", width=10)
    bt.add_column("Deals", justify="right", width=8)
    bt.add_column("Row Groups", justify="right", width=12)
    for b in batches:
        bt.add_row(str(b["seq"]), f"[cyan]{b['stage']}[/cyan]", str(b["deal_count"] or ""), str(b["row_group_count"] or ""))
    layout["batches"].update(bt)

    tasks = get_tasks(run_id)
    tt = Table(title=f"Tasks ({len(tasks)})", box=box.SIMPLE, expand=True)
    tt.add_column("Task ID", style="dim", width=10)
    tt.add_column("State", width=12)
    tt.add_column("Processed", justify="right", width=10)
    tt.add_column("Total", justify="right", width=8)
    for t in tasks:
        tt.add_row(str(t["id"])[:8], f"[cyan]{t['state']}[/cyan]", str(t["processed_deals"]), str(t["deal_count"]))
    layout["tasks"].update(tt)

    return layout


def monitor_run(run_id: str):
    console.print(f"\n[bold]Monitoring run:[/bold] [cyan]{run_id}[/cyan]")
    console.print("[dim]Press Ctrl+C to exit[/dim]\n")
    try:
        with Live(refresh_per_second=4, screen=True) as live:
            while True:
                layout = render_run_screen(run_id)
                live.update(layout)
                run = get_run(run_id)
                if run and run["body"].get("state") in ("succeeded", "failed", "canceled"):
                    time.sleep(config.refresh_interval)
                    layout = render_run_screen(run_id)
                    live.update(layout)
                    break
                time.sleep(config.refresh_interval)
    except KeyboardInterrupt:
        console.print("\n[yellow]Monitoring stopped.[/yellow]")


def list_deals(run_id: str):
    deals = get_deal_ids(run_id)
    if not deals:
        console.print("[yellow]No results for this run.[/yellow]")
        return
    console.print(f"\n[bold]Total deals:[/bold] {len(deals)}")
    console.print(f"[dim]Range: {deals[0]} ... {deals[-1]}[/dim]")
    preview = deals[:20]
    table = Table(title="First deals", box=box.SIMPLE)
    table.add_column("Deal ID", style="cyan", justify="right")
    for d in preview:
        table.add_row(str(d))
    if len(deals) > 20:
        table.add_row(f"... and {len(deals) - 20} more")
    console.print(table)


def view_deal(run_id: str, deal_id: int):
    console.print(f"\n[bold cyan]Deal {deal_id}[/bold cyan]")
    console.print(f"[dim]run_id: {run_id}[/dim]\n")

    cashflow = get_deal_cashflow(run_id, deal_id)
    if not cashflow:
        console.print("[yellow]No data for this deal.[/yellow]")
        return

    cf_table = Table(title=f"Cashflow ({len(cashflow)} events)", box=box.ROUNDED)
    cf_table.add_column("#", style="dim", justify="right", width=4)
    cf_table.add_column("Payment Date", style="green", width=12)
    cf_table.add_column("Type", style="yellow", width=18)
    cf_table.add_column("Amount", justify="right", width=16)
    cf_table.add_column("Balance", justify="right", width=16)
    cf_table.add_column("Days", justify="right", width=6)
    for f in cashflow:
        cf_table.add_row(str(f["flow_seq"]), f["payment_date"].strftime("%Y-%m-%d"), f["flow_type"],
                         f"{f['amount']:,.2f}", f"{f['balance_after']:,.2f}", str(f["accrual_days"]))
    console.print(cf_table)

    pv = get_deal_pv(run_id, deal_id)
    if not pv:
        console.print("[yellow]No PV data.[/yellow]")
        return

    flows = {}
    for row in pv:
        seq = row["flow_seq"]
        if seq not in flows:
            flows[seq] = {"payment_date": row["payment_date"], "flow_type": row["flow_type"], "amount": row["amount"], "scenarios": {}}
        flows[seq]["scenarios"][row["scenario_code"]] = row["pv_amount"]

    pv_table = Table(title=f"PV by scenario ({len(flows)} payments x 7 scenarios)", box=box.ROUNDED)
    pv_table.add_column("#", style="dim", justify="right", width=4)
    pv_table.add_column("Date", style="green", width=12)
    pv_table.add_column("Type", style="yellow", width=14)
    pv_table.add_column("Amount", justify="right", width=14)
    for sc in SCENARIOS:
        pv_table.add_column(sc.replace("parallel_", "p_").replace("short_", "s_"), justify="right", width=12, style="magenta")

    for seq in sorted(flows):
        d = flows[seq]
        row = [str(seq), d["payment_date"].strftime("%Y-%m-%d"), d["flow_type"], f"{d['amount']:,.2f}"]
        for sc in SCENARIOS:
            v = d["scenarios"].get(sc)
            row.append(f"{v:,.2f}" if v is not None else "-")
        pv_table.add_row(*row)
    console.print(pv_table)

    console.print("\n[bold]PV totals by scenario:[/bold]")
    summary = Table(box=box.SIMPLE)
    summary.add_column("Scenario", style="cyan", width=16)
    summary.add_column("PV Sum", justify="right", width=18)
    for sc in SCENARIOS:
        total = sum(r["pv_amount"] for r in pv if r["scenario_code"] == sc)
        summary.add_row(sc, f"{total:,.2f}")
    console.print(summary)


def export_deal(run_id: str, deal_id: int, output: str = None) -> str:
    if not output:
        output = f"deal_{deal_id}.xlsx"
    console.print(f"[bold]Export deal {deal_id} -> {output}[/bold]")

    cf = get_deal_cashflow(run_id, deal_id)
    pv = get_deal_pv(run_id, deal_id)
    if not cf:
        console.print("[yellow]No data.[/yellow]")
        return ""

    cf_df = pd.DataFrame(cf)
    cf_df["payment_date"] = pd.to_datetime(cf_df["payment_date"])
    pv_df = pd.DataFrame(pv)
    pv_df["payment_date"] = pd.to_datetime(pv_df["payment_date"])

    pivot = None
    if not pv_df.empty:
        pivot = pv_df.pivot_table(index=["flow_seq", "payment_date", "flow_type", "amount"],
                                  columns="scenario_code", values="pv_amount", aggfunc="sum").reset_index()
        ordered = [c for c in ["flow_seq", "payment_date", "flow_type", "amount"] + SCENARIOS if c in pivot.columns]
        pivot = pivot[ordered]

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        cf_df.to_excel(writer, sheet_name="Cashflow", index=False)
        pv_df.to_excel(writer, sheet_name="PV_All", index=False)
        if pivot is not None:
            pivot.to_excel(writer, sheet_name="PV_Summary", index=False)

    console.print(f"[green]Saved: {output}[/green]")
    return output


def export_run(run_id: str, output: str = None) -> str:
    cf_count = count_cashflow_rows(run_id)
    pv_count = count_pv_rows(run_id)

    console.print(f"[bold]Export run -> checking size...[/bold]")
    console.print(f"  Cashflow rows: {cf_count:,}")
    console.print(f"  PV rows: {pv_count:,}")

    if cf_count > EXCEL_ROW_LIMIT or pv_count > EXCEL_ROW_LIMIT:
        console.print(f"\n[yellow]Dataset too large for Excel (limit {EXCEL_ROW_LIMIT:,} rows).[/yellow]")
        console.print(f"[yellow]Exporting to CSV instead.[/yellow]\n")
        return _export_run_csv(run_id, cf_count, pv_count)
    else:
        return _export_run_excel(run_id, cf_count, pv_count, output)


def _export_run_csv(run_id: str, cf_count: int, pv_count: int) -> str:
    cf_output = f"run_{run_id[:8]}_cashflow.csv"
    pv_output = f"run_{run_id[:8]}_pv.csv"

    conn = get_connection()

    with Progress(
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TextColumn("|"),
        TextColumn("{task.fields[rows]:,} rows"),
        transient=False,
    ) as progress:

        cf_task = progress.add_task("Exporting Cashflow...", total=cf_count, rows=0)
        with open(cf_output, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f, delimiter=';')
            writer.writerow(["deal_id", "flow_seq", "payment_date", "flow_type", "amount", "balance_after", "accrual_days"])
            cur = conn.cursor(name='cf_cursor')
            cur.itersize = EXPORT_CHUNK_SIZE
            cur.execute("SELECT deal_id, flow_seq, payment_date, flow_type, amount, balance_after, accrual_days FROM worker_results.cashflow WHERE run_id=%s ORDER BY deal_id, flow_seq", (run_id,))
            written = 0
            while True:
                rows = cur.fetchmany(EXPORT_CHUNK_SIZE)
                if not rows:
                    break
                for r in rows:
                    writer.writerow([r[0], r[1], r[2].strftime("%Y-%m-%d") if r[2] else "", r[3], r[4], r[5], r[6]])
                written += len(rows)
                progress.update(cf_task, advance=len(rows), rows=written)
            cur.close()

        pv_task = progress.add_task("Exporting PV...", total=pv_count, rows=0)
        with open(pv_output, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f, delimiter=';')
            writer.writerow(["deal_id", "flow_seq", "payment_date", "flow_type", "amount", "scenario_code", "pv_amount"])
            cur = conn.cursor(name='pv_cursor')
            cur.itersize = EXPORT_CHUNK_SIZE
            cur.execute("""
                SELECT p.deal_id, p.flow_seq, c.payment_date, c.flow_type, c.amount, p.scenario_code, p.pv_amount
                FROM worker_results.pv p
                JOIN worker_results.cashflow c ON c.run_id=p.run_id AND c.batch_id=p.batch_id AND c.task_id=p.task_id AND c.deal_id=p.deal_id AND c.flow_seq=p.flow_seq
                WHERE p.run_id=%s ORDER BY p.deal_id, p.flow_seq, p.scenario_code
            """, (run_id,))
            written = 0
            while True:
                rows = cur.fetchmany(EXPORT_CHUNK_SIZE)
                if not rows:
                    break
                for r in rows:
                    writer.writerow([r[0], r[1], r[2].strftime("%Y-%m-%d") if r[2] else "", r[3], r[4], r[5], r[6]])
                written += len(rows)
                progress.update(pv_task, advance=len(rows), rows=written)
            cur.close()

    conn.close()
    console.print(f"\n[green]Saved: {cf_output} ({cf_count:,} rows)[/green]")
    console.print(f"[green]Saved: {pv_output} ({pv_count:,} rows)[/green]")
    return cf_output


def _export_run_excel(run_id: str, cf_count: int, pv_count: int, output: str = None) -> str:
    if not output:
        output = f"run_{run_id[:8]}.xlsx"

    console.print(f"[bold]Export run -> {output}[/bold]")
    conn = get_connection()

    with Progress(
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        transient=True,
    ) as progress:
        cf_task = progress.add_task("Loading Cashflow...", total=cf_count)
        cur = conn.cursor(name='cf_export')
        cur.itersize = EXPORT_CHUNK_SIZE
        cur.execute("SELECT deal_id, flow_seq, payment_date, flow_type, amount, balance_after, accrual_days FROM worker_results.cashflow WHERE run_id=%s ORDER BY deal_id, flow_seq", (run_id,))
        cf_rows = []
        while True:
            rows = cur.fetchmany(EXPORT_CHUNK_SIZE)
            if not rows:
                break
            cf_rows.extend(rows)
            progress.update(cf_task, advance=len(rows))
        cur.close()

        pv_task = progress.add_task("Loading PV...", total=pv_count)
        cur = conn.cursor(name='pv_export')
        cur.itersize = EXPORT_CHUNK_SIZE
        cur.execute("""
            SELECT p.deal_id, p.flow_seq, c.payment_date, c.flow_type, c.amount, p.scenario_code, p.pv_amount
            FROM worker_results.pv p
            JOIN worker_results.cashflow c ON c.run_id=p.run_id AND c.batch_id=p.batch_id AND c.task_id=p.task_id AND c.deal_id=p.deal_id AND c.flow_seq=p.flow_seq
            WHERE p.run_id=%s ORDER BY p.deal_id, p.flow_seq, p.scenario_code
        """, (run_id,))
        pv_rows = []
        while True:
            rows = cur.fetchmany(EXPORT_CHUNK_SIZE)
            if not rows:
                break
            pv_rows.extend(rows)
            progress.update(pv_task, advance=len(rows))
        cur.close()

    conn.close()

    cf_df = pd.DataFrame(cf_rows, columns=["deal_id", "flow_seq", "payment_date", "flow_type", "amount", "balance_after", "accrual_days"])
    cf_df["payment_date"] = pd.to_datetime(cf_df["payment_date"])

    pv_df = pd.DataFrame(pv_rows, columns=["deal_id", "flow_seq", "payment_date", "flow_type", "amount", "scenario_code", "pv_amount"])
    pv_df["payment_date"] = pd.to_datetime(pv_df["payment_date"])

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        cf_df.to_excel(writer, sheet_name="Cashflow", index=False)
        pv_df.to_excel(writer, sheet_name="PV", index=False)

    console.print(f"[green]Saved: {output} (CF: {len(cf_df):,}, PV: {len(pv_df):,})[/green]")
    return output


def run_million_deals(profile: str, deals: int, report_date: str):
    from generator import generate_deals, PROFILES

    prof = PROFILES.get(profile)
    if not prof:
        console.print(f"[red]Unknown profile: {profile}[/red]")
        return

    output_csv = Path(f"generated_{profile}_{deals}.csv")
    try:
        generate_deals(count=deals, profile=profile, report_date=report_date, output_path=output_csv)
    except Exception as e:
        console.print(f"[bold red]Generation error: {e}[/bold red]")
        return

    try:
        snapshot_id = upload_csv_to_s3(output_csv, source=f"million_{profile}")
    except Exception as e:
        console.print(f"[bold red]Upload error: {e}[/bold red]")
        return

    console.print(f"\n[dim]Waiting for run registration (5 sec)...[/dim]")
    time.sleep(5)

    runs = get_runs()
    run_id = None
    for r in runs:
        if r["snapshot_id"] == snapshot_id:
            run_id = r["id"]
            break

    if run_id:
        console.print(f"[green]Run found: {run_id}[/green]")
        if Confirm.ask("Start monitoring?"):
            monitor_run(run_id)
    else:
        console.print(f"[yellow]Run not yet registered. Check later with snapshot_id: {snapshot_id}[/yellow]")

    if output_csv.exists() and Confirm.ask("Delete temporary CSV file?"):
        output_csv.unlink()
        console.print("[dim]File deleted.[/dim]")


def show_runs_table() -> list:
    runs = get_runs()
    if not runs:
        console.print("[yellow]No runs found.[/yellow]")
        return []

    table = Table(title="Runs", box=box.ROUNDED)
    table.add_column("#", style="dim", justify="right", width=4)
    table.add_column("Run ID", style="cyan", width=10)
    table.add_column("Snapshot ID", style="green", width=24)
    table.add_column("State", width=12)
    table.add_column("Deals", justify="right", width=10)
    table.add_column("Batches", justify="right", width=8)
    table.add_column("Ready", justify="center", width=6)
    table.add_column("Updated", width=18)

    for i, run in enumerate(runs, 1):
        st = run["state"]
        style = STATE_STYLE.get(st, "white")
        ready = "YES" if run["results_ready"] else "NO"
        table.add_row(
            str(i), str(run["id"])[:8], (run["snapshot_id"] or "")[:22],
            f"[{style}]{st}[/{style}]",
            str(run["total_deals"] or 0), str(run["total_batches"] or 0),
            ready, run["updated_at"].strftime("%Y-%m-%d %H:%M"),
        )
    console.print(table)
    return runs


def pick_run() -> Optional[str]:
    runs = show_runs_table()
    if not runs:
        return None
    idx = IntPrompt.ask("\nSelect run by number (0 = cancel)", default=1)
    if idx == 0 or idx < 1 or idx > len(runs):
        return None
    return runs[idx - 1]["id"]


def interactive_menu():
    while True:
        console.print("\n[bold cyan]==================================================[/bold cyan]")
        console.print("[bold cyan]   Tzimmes Team - Unified Monitoring & Control[/bold cyan]")
        console.print("[bold cyan]==================================================[/bold cyan]\n")

        console.print("  [bold]Monitoring:[/bold]")
        console.print("    [bold]1.[/bold] List runs")
        console.print("    [bold]2.[/bold] Monitor run (live)")
        console.print("    [bold]3.[/bold] List deals in run")
        console.print("    [bold]4.[/bold] View deal (events + PV)")

        console.print("\n  [bold]Export:[/bold]")
        console.print("    [bold]5.[/bold] Export deal to Excel")
        console.print("    [bold]6.[/bold] Export entire run")

        console.print("\n  [bold]Launch:[/bold]")
        console.print("    [bold]7.[/bold] Upload deals file (Excel -> S3)")
        console.print("    [bold]8.[/bold] Generate and run 1M+ deals")

        console.print("\n  [bold]0.[/bold] Exit")

        choice = Prompt.ask("\nChoice", default="0")

        if choice == "0":
            console.print("[dim]Goodbye.[/dim]")
            break

        elif choice == "1":
            show_runs_table()

        elif choice == "2":
            run_id = pick_run()
            if run_id:
                monitor_run(run_id)

        elif choice == "3":
            run_id = pick_run()
            if run_id:
                list_deals(run_id)

        elif choice == "4":
            run_id = pick_run()
            if run_id:
                deal_id = IntPrompt.ask("Enter deal_id")
                view_deal(run_id, deal_id)

        elif choice == "5":
            run_id = pick_run()
            if run_id:
                deal_id = IntPrompt.ask("Enter deal_id")
                export_deal(run_id, deal_id)

        elif choice == "6":
            run_id = pick_run()
            if run_id:
                export_run(run_id)

        elif choice == "7":
            file_path = Prompt.ask("Path to Excel/CSV file")
            file_path = Path(file_path)
            if not file_path.exists():
                console.print("[red]File not found.[/red]")
            else:
                try:
                    upload_to_s3(file_path)
                except Exception as e:
                    console.print(f"[red]Error: {e}[/red]")

        elif choice == "8":
            console.print("\n[bold]Select profile:[/bold]")
            console.print("  [bold]1.[/bold] light    (fast, ~2.2 CF/deal, short terms)")
            console.print("  [bold]2.[/bold] balanced (medium, ~12 CF/deal, mixed terms)")
            console.print("  [bold]3.[/bold] heavy    (heavy, ~430 CF/deal, terms up to 40y)")

            profile_choice = Prompt.ask("\nProfile", default="2")
            profile_map = {"1": "light", "2": "balanced", "3": "heavy"}
            profile = profile_map.get(profile_choice, "balanced")

            deals = IntPrompt.ask("Number of deals", default=1_000_000)
            from generator import market_snapshot
            report_date, _ = market_snapshot()
            console.print(f"Report date: {report_date}")

            if Confirm.ask(f"\nRun {deals:,} deals (profile: {profile})?"):
                run_million_deals(profile=profile, deals=deals, report_date=report_date)

        else:
            console.print("[red]Invalid choice.[/red]")

        if choice != "0":
            input("\nPress Enter to continue...")


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 1:
        try:
            interactive_menu()
        except KeyboardInterrupt:
            console.print("\n[yellow]Interrupted. Goodbye.[/yellow]")
        except Exception as e:
            console.print(f"\n[bold red]Critical error: {e}[/bold red]")
            console.print_exception(show_locals=False)
    else:
        console.print("[yellow]Interactive mode: run without arguments[/yellow]")
        console.print("[dim]Example: python main.py[/dim]")