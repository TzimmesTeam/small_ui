# export.py
"""Экспорт результатов в Excel (openpyxl через pandas)."""
import pandas as pd
from pathlib import Path
from rich.console import Console

from db import get_deal_cashflow, get_deal_pv, get_all_cashflow, get_all_pv

console = Console()

SCENARIOS = [
    "base", "parallel_up", "parallel_down",
    "steepener", "flattener", "short_up", "short_down",
]


def export_deal(run_id: str, deal_id: int, output: str = None) -> str:
    """Экспорт одной сделки в Excel (3 листа)."""
    if not output:
        output = f"deal_{deal_id}.xlsx"

    console.print(f"[bold]Экспорт сделки {deal_id} → {output}[/bold]")

    cf = get_deal_cashflow(run_id, deal_id)
    pv = get_deal_pv(run_id, deal_id)

    if not cf:
        console.print("[yellow]Нет данных.[/yellow]")
        return ""

    cf_df = pd.DataFrame(cf)
    cf_df["payment_date"] = pd.to_datetime(cf_df["payment_date"])

    pv_df = pd.DataFrame(pv)
    pv_df["payment_date"] = pd.to_datetime(pv_df["payment_date"])

    # Сводная таблица: строки = платежи, столбцы = сценарии
    pivot = None
    if not pv_df.empty:
        pivot = pv_df.pivot_table(
            index=["flow_seq", "payment_date", "flow_type", "amount"],
            columns="scenario_code",
            values="pv_amount",
            aggfunc="sum",
        ).reset_index()
        # Упорядочиваем столбцы сценариев
        ordered = [c for c in ["flow_seq", "payment_date", "flow_type", "amount"] + SCENARIOS
                   if c in pivot.columns]
        pivot = pivot[ordered]

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        cf_df.to_excel(writer, sheet_name="Cashflow", index=False)
        pv_df.to_excel(writer, sheet_name="PV_All", index=False)
        if pivot is not None:
            pivot.to_excel(writer, sheet_name="PV_Summary", index=False)

    console.print(f"[green]✅ Сохранено: {output}[/green]")
    console.print(f"   Листы: Cashflow ({len(cf_df)} строк), "
                  f"PV_All ({len(pv_df)} строк), PV_Summary")
    return output


def export_run(run_id: str, output: str = None) -> str:
    """Экспорт всех сделок запуска в один Excel-файл."""
    if not output:
        output = f"run_{run_id[:8]}.xlsx"

    console.print(f"[bold]Экспорт запуска → {output}[/bold]")
    console.print("[dim]Загрузка данных из БД…[/dim]")

    cf = get_all_cashflow(run_id)
    pv = get_all_pv(run_id)

    if not cf:
        console.print("[yellow]Нет данных.[/yellow]")
        return ""

    cf_df = pd.DataFrame(cf)
    cf_df["payment_date"] = pd.to_datetime(cf_df["payment_date"])

    pv_df = pd.DataFrame(pv)
    pv_df["payment_date"] = pd.to_datetime(pv_df["payment_date"])

    console.print(f"   Cashflow: {len(cf_df):,} строк")
    console.print(f"   PV:       {len(pv_df):,} строк")

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        cf_df.to_excel(writer, sheet_name="Cashflow", index=False)
        pv_df.to_excel(writer, sheet_name="PV", index=False)

    console.print(f"[green]✅ Сохранено: {output}[/green]")
    return output