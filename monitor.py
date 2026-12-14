# monitor.py
"""Живой мониторинг запуска: этапы, прогресс, батчи, задачи."""
import time
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.layout import Layout
from rich.live import Live
from rich.text import Text
from rich import box

from db import get_run, get_batches, get_tasks, get_progress
from config import config

console = Console()

# Цвета состояний
STATE_STYLE = {
    "waiting":   "yellow",
    "preparing": "blue",
    "running":   "cyan bold",
    "succeeded": "green bold",
    "failed":    "red bold",
    "canceled":  "magenta",
}

STAGE_STYLE = {
    "cashflow": "cyan",
    "pv":       "blue",
    "done":     "green",
    "failed":   "red",
}

TASK_STYLE = {
    "pending":    "dim",
    "publishing": "blue",
    "sent":       "cyan bold",
    "done":       "green",
}

PIPELINE_STAGES = ["waiting", "preparing", "running", "succeeded"]
PIPELINE_LABELS = ["Ожидание", "Подготовка", "Расчёт", "Готово"]


# ─────────────────────────────────────────────────────────────
# Пайплайн этапов
# ─────────────────────────────────────────────────────────────

def _render_pipeline(state: str) -> Text:
    """Визуальный пайплайн этапов."""
    text = Text()
    current_idx = PIPELINE_STAGES.index(state) if state in PIPELINE_STAGES else -1
    failed = state == "failed"

    for i, (stage, label) in enumerate(zip(PIPELINE_STAGES, PIPELINE_LABELS)):
        if i > 0:
            text.append("  →  ", style="dim")

        if state == "canceled":
            text.append(f"[{label}]", style="dim strike")
        elif failed and stage == "running":
            text.append(f"[✗ {label}]", style="red bold")
        elif i < current_idx:
            text.append(f"[✓ {label}]", style="green")
        elif i == current_idx:
            text.append(f"[▶ {label}]", style="cyan bold")
        else:
            text.append(f"[{label}]", style="dim")

    return text


# ─────────────────────────────────────────────────────────────
# Рендер экрана
# ─────────────────────────────────────────────────────────────

def render_run_screen(run_id: str) -> Layout:
    """Полный экран мониторинга запуска."""
    run = get_run(run_id)
    if not run:
        layout = Layout()
        layout.update(Panel(f"[red]Запуск {run_id} не найден[/red]"))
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

    # ── Layout ──
    layout = Layout()
    layout.split_column(
        Layout(name="header", size=5),
        Layout(name="stats", size=8),
        Layout(name="batches", ratio=2),
        Layout(name="tasks", ratio=1),
    )

    # ── Заголовок + пайплайн ──
    pipeline = _render_pipeline(state)
    header_text = Text.assemble(
        ("Snapshot: ", "bold"), (run["snapshot_id"], "cyan"), "\n",
        ("Состояние: ", "bold"),
        (state, STATE_STYLE.get(state, "white")), "\n",
    )
    header_text.append(pipeline)
    layout["header"].update(Panel(header_text, box=box.ROUNDED))

    # ── Статистика ──
    pct = (committed / total_deals * 100) if total_deals else 0
    bar_len = 40
    filled = int(bar_len * pct / 100)
    bar = "█" * filled + "░" * (bar_len - filled)

    stats_text = (
        f"[bold]Прогресс:[/bold] [{pct:5.1f}%] {bar}\n"
        f"[bold]Всего сделок:[/bold] {total_deals}   "
        f"[bold]Батчей:[/bold] {total_batches}\n"
        f"[green]✓ Записано в БД:[/green] {committed} сделок   "
        f"[cyan]⚙ В процессе:[/cyan] {inflight} сделок\n"
        f"[bold]Строк Cashflow:[/bold] {cf_rows:,}   "
        f"[bold]Строк PV:[/bold] {pv_rows:,}\n"
        f"[bold]Результаты готовы:[/bold] "
        f"{'✅ Да' if results_ready else '⏳ Нет'}"
    )
    layout["stats"].update(Panel(stats_text, title="Прогресс", box=box.ROUNDED))

    # ── Батчи ──
    batches = get_batches(run_id)
    bt = Table(title=f"Батчи ({len(batches)})", box=box.SIMPLE_HEAVY, expand=True)
    bt.add_column("Seq", style="cyan", justify="right", width=5)
    bt.add_column("Stage", width=10)
    bt.add_column("Deals", justify="right", width=8)
    bt.add_column("Row Groups", justify="right", width=12)
    bt.add_column("First RG", justify="right", width=10)

    for b in batches:
        stage = b["stage"]
        style = STAGE_STYLE.get(stage, "white")
        bt.add_row(
            str(b["seq"]),
            f"[{style}]{stage}[/{style}]",
            str(b["deal_count"] or ""),
            str(b["row_group_count"] or ""),
            str(b["first_row_group"] or ""),
        )
    layout["batches"].update(bt)

    # ── Задачи ──
    tasks = get_tasks(run_id)
    tt = Table(title=f"Задачи ({len(tasks)})", box=box.SIMPLE, expand=True)
    tt.add_column("Task ID", style="dim", width=10)
    tt.add_column("State", width=12)
    tt.add_column("Processed", justify="right", width=10)
    tt.add_column("Total", justify="right", width=8)
    tt.add_column("Прогресс", width=20)

    for t in tasks:
        st = t["state"]
        style = TASK_STYLE.get(st, "white")
        proc = t["processed_deals"] or 0
        total = t["deal_count"] or 0
        if total > 0:
            p = proc / total
            mini_bar = "█" * int(10 * p) + "░" * (10 - int(10 * p))
        else:
            mini_bar = ""
        tt.add_row(
            str(t["id"])[:8],
            f"[{style}]{st}[/{style}]",
            str(proc),
            str(total),
            mini_bar,
        )
    layout["tasks"].update(tt)

    return layout


# ─────────────────────────────────────────────────────────────
# Живой мониторинг
# ─────────────────────────────────────────────────────────────

def monitor_run(run_id: str):
    """Мониторинг запуска в реальном времени (обновление каждые N сек)."""
    console.print(f"\n[bold]Мониторинг запуска:[/bold] [cyan]{run_id}[/cyan]")
    console.print("[dim]Нажмите Ctrl+C для выхода[/dim]\n")

    try:
        with Live(refresh_per_second=4, screen=True) as live:
            while True:
                layout = render_run_screen(run_id)
                live.update(layout)

                run = get_run(run_id)
                if run and run["body"].get("state") in (
                    "succeeded", "failed", "canceled"
                ):
                    # Финальный рендер и выход
                    time.sleep(config.refresh_interval)
                    layout = render_run_screen(run_id)
                    live.update(layout)
                    break

                time.sleep(config.refresh_interval)

    except KeyboardInterrupt:
        console.print("\n[yellow]Мониторинг остановлен.[/yellow]")