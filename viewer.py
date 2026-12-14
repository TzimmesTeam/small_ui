# viewer.py
"""Просмотр сделок: платежи (события) и PV по сценариям."""
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box

from db import get_deal_cashflow, get_deal_pv, get_deal_ids

console = Console()

SCENARIOS = [
    "base", "parallel_up", "parallel_down",
    "steepener", "flattener", "short_up", "short_down",
]


def list_deals(run_id: str):
    """Список всех сделок в запуске."""
    deals = get_deal_ids(run_id)
    if not deals:
        console.print("[yellow]Нет результатов для этого запуска.[/yellow]")
        return

    console.print(f"\n[bold]Всего сделок:[/bold] {len(deals)}")
    console.print(f"[dim]Диапазон: {deals[0]} … {deals[-1]}[/dim]")

    # Показываем первые 20
    preview = deals[:20]
    table = Table(title="Первые сделки", box=box.SIMPLE)
    table.add_column("Deal ID", style="cyan", justify="right")
    for d in preview:
        table.add_row(str(d))
    if len(deals) > 20:
        table.add_row(f"… и ещё {len(deals) - 20}")
    console.print(table)


def view_deal(run_id: str, deal_id: int):
    """Полный обзор сделки: платежи + PV по сценариям."""
    console.print(f"\n[bold cyan]Сделка {deal_id}[/bold cyan]")
    console.print(f"[dim]run_id: {run_id}[/dim]\n")

    # ── Платежи (события) ──
    cashflow = get_deal_cashflow(run_id, deal_id)
    if not cashflow:
        console.print("[yellow]Нет данных по этой сделке.[/yellow]")
        return

    cf_table = Table(
        title=f"Денежные потоки ({len(cashflow)} событий)",
        box=box.ROUNDED,
    )
    cf_table.add_column("#", style="dim", justify="right", width=4)
    cf_table.add_column("Дата платежа", style="green", width=12)
    cf_table.add_column("Тип", style="yellow", width=18)
    cf_table.add_column("Сумма", justify="right", width=16)
    cf_table.add_column("Остаток", justify="right", width=16)
    cf_table.add_column("Дней", justify="right", width=6)

    for f in cashflow:
        cf_table.add_row(
            str(f["flow_seq"]),
            f["payment_date"].strftime("%Y-%m-%d"),
            f["flow_type"],
            f"{f['amount']:,.2f}",
            f"{f['balance_after']:,.2f}",
            str(f["accrual_days"]),
        )
    console.print(cf_table)

    # ── PV по сценариям ──
    pv = get_deal_pv(run_id, deal_id)
    if not pv:
        console.print("[yellow]Нет данных PV.[/yellow]")
        return

    # Группируем по flow_seq
    flows = {}
    for row in pv:
        seq = row["flow_seq"]
        if seq not in flows:
            flows[seq] = {
                "payment_date": row["payment_date"],
                "flow_type": row["flow_type"],
                "amount": row["amount"],
                "scenarios": {},
            }
        flows[seq]["scenarios"][row["scenario_code"]] = row["pv_amount"]

    pv_table = Table(
        title=f"Present Value по сценариям ({len(flows)} платежей × 7 сценариев)",
        box=box.ROUNDED,
    )
    pv_table.add_column("#", style="dim", justify="right", width=4)
    pv_table.add_column("Дата", style="green", width=12)
    pv_table.add_column("Тип", style="yellow", width=14)
    pv_table.add_column("Сумма", justify="right", width=14)
    for sc in SCENARIOS:
        pv_table.add_column(sc.replace("parallel_", "p_").replace("short_", "s_"),
                            justify="right", width=12, style="magenta")

    for seq in sorted(flows):
        d = flows[seq]
        row = [
            str(seq),
            d["payment_date"].strftime("%Y-%m-%d"),
            d["flow_type"],
            f"{d['amount']:,.2f}",
        ]
        for sc in SCENARIOS:
            v = d["scenarios"].get(sc)
            row.append(f"{v:,.2f}" if v is not None else "—")
        pv_table.add_row(*row)

    console.print(pv_table)

    # ── Итог по сценариям ──
    console.print("\n[bold]Итоговая сумма PV по сценариям:[/bold]")
    summary = Table(box=box.SIMPLE)
    summary.add_column("Сценарий", style="cyan", width=16)
    summary.add_column("Сумма PV", justify="right", width=18)
    for sc in SCENARIOS:
        total = sum(r["pv_amount"] for r in pv if r["scenario_code"] == sc)
        summary.add_row(sc, f"{total:,.2f}")
    console.print(summary)