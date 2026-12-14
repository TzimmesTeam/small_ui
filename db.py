# db.py
"""Работа с PostgreSQL: запуски, батчи, задачи, результаты."""
import psycopg2
import psycopg2.extras
from typing import List, Dict, Any, Optional
from config import config


def get_connection():
    """Создать подключение к БД."""
    return psycopg2.connect(
        host=config.pg_host,
        port=config.pg_port,
        user=config.pg_user,
        password=config.pg_password,
        database=config.pg_database,
    )


# ─────────────────────────────────────────────────────────────
# Запуски (runs)
# ─────────────────────────────────────────────────────────────

def get_runs(limit: int = 50) -> List[Dict[str, Any]]:
    """Список всех запусков."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT
                    id,
                    snapshot_id,
                    body->>'state'                AS state,
                    (body->>'total_deals')::int    AS total_deals,
                    (body->>'total_batches')::int  AS total_batches,
                    (body->>'results_ready')::bool AS results_ready,
                    body->>'report_dttm'           AS report_dttm,
                    body->>'prepared_uri'          AS prepared_uri,
                    body->>'error'                 AS error,
                    updated_at
                FROM cp_runs
                ORDER BY updated_at DESC
                LIMIT %s
            """, (limit,))
            return cur.fetchall()


def get_run(run_id: str) -> Optional[Dict[str, Any]]:
    """Детали одного запуска."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT id, snapshot_id, body, updated_at
                FROM cp_runs
                WHERE id = %s
            """, (run_id,))
            return cur.fetchone()


# ─────────────────────────────────────────────────────────────
# Батчи и задачи
# ─────────────────────────────────────────────────────────────

def get_batches(run_id: str) -> List[Dict[str, Any]]:
    """Батчи запуска."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT
                    id,
                    seq,
                    body->>'stage'                   AS stage,
                    (body->>'deal_count')::int        AS deal_count,
                    (body->>'first_row_group')::int   AS first_row_group,
                    (body->>'row_group_count')::int   AS row_group_count
                FROM cp_batches
                WHERE run_id = %s
                ORDER BY seq
            """, (run_id,))
            return cur.fetchall()


def get_tasks(run_id: str) -> List[Dict[str, Any]]:
    """Задачи запуска (включая прогресс)."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT
                    id,
                    state,
                    processed_deals,
                    (payload->>'deal_count')::int AS deal_count,
                    payload->>'batch_id'           AS batch_id,
                    available_at,
                    lease_until
                FROM cp_tasks
                WHERE run_id = %s
                ORDER BY available_at
            """, (run_id,))
            return cur.fetchall()


# ─────────────────────────────────────────────────────────────
# Прогресс расчёта
# ─────────────────────────────────────────────────────────────

def get_progress(run_id: str) -> Dict[str, int]:
    """
    Сводный прогресс:
      - inflight  : сколько сделок сейчас «в работе» у воркеров
      - committed : сколько сделок уже записано в БД
      - cf        : строк cashflow записано
      - pv        : строк pv записано
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT jsonb_build_object(
                    'inflight',  COALESCE((SELECT SUM(processed_deals)
                                           FROM cp_tasks
                                           WHERE run_id = %(rid)s AND state = 'sent'), 0),
                    'committed', COALESCE((SELECT SUM(deal_count)
                                           FROM worker_results.completed_attempts
                                           WHERE run_id = %(rid)s), 0),
                    'cf',        COALESCE((SELECT SUM(cashflow_count)
                                           FROM worker_results.completed_attempts
                                           WHERE run_id = %(rid)s), 0),
                    'pv',        COALESCE((SELECT SUM(pv_count)
                                           FROM worker_results.completed_attempts
                                           WHERE run_id = %(rid)s), 0)
                ) AS progress
            """, {"rid": run_id})
            row = cur.fetchone()
            return row["progress"] if row else {}


# ─────────────────────────────────────────────────────────────
# Результаты по сделкам
# ─────────────────────────────────────────────────────────────

def get_deal_ids(run_id: str) -> List[int]:
    """Все deal_id в запуске."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT DISTINCT deal_id
                FROM worker_results.cashflow
                WHERE run_id = %s
                ORDER BY deal_id
            """, (run_id,))
            return [r[0] for r in cur.fetchall()]


def get_deal_cashflow(run_id: str, deal_id: int) -> List[Dict[str, Any]]:
    """Все платежи (события) по сделке."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT deal_id, flow_seq, payment_date, flow_type,
                       amount, balance_after, accrual_days
                FROM worker_results.cashflow
                WHERE run_id = %s AND deal_id = %s
                ORDER BY flow_seq
            """, (run_id, deal_id))
            return cur.fetchall()


def get_deal_pv(run_id: str, deal_id: int) -> List[Dict[str, Any]]:
    """PV по всем сценариям для каждого платежа сделки."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT p.deal_id, p.flow_seq, c.payment_date, c.flow_type,
                       c.amount, p.scenario_code, p.pv_amount
                FROM worker_results.pv p
                JOIN worker_results.cashflow c
                  ON  c.run_id   = p.run_id
                  AND c.batch_id = p.batch_id
                  AND c.task_id  = p.task_id
                  AND c.deal_id  = p.deal_id
                  AND c.flow_seq = p.flow_seq
                WHERE p.run_id = %s AND p.deal_id = %s
                ORDER BY p.flow_seq, p.scenario_code
            """, (run_id, deal_id))
            return cur.fetchall()


def get_all_cashflow(run_id: str) -> List[Dict[str, Any]]:
    """Все платежи по всем сделкам запуска (для экспорта)."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT deal_id, flow_seq, payment_date, flow_type,
                       amount, balance_after, accrual_days
                FROM worker_results.cashflow
                WHERE run_id = %s
                ORDER BY deal_id, flow_seq
            """, (run_id,))
            return cur.fetchall()


def get_all_pv(run_id: str) -> List[Dict[str, Any]]:
    """Все PV по всем сделкам запуска (для экспорта)."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT p.deal_id, p.flow_seq, c.payment_date, c.flow_type,
                       c.amount, p.scenario_code, p.pv_amount
                FROM worker_results.pv p
                JOIN worker_results.cashflow c
                  ON  c.run_id   = p.run_id
                  AND c.batch_id = p.batch_id
                  AND c.task_id  = p.task_id
                  AND c.deal_id  = p.deal_id
                  AND c.flow_seq = p.flow_seq
                WHERE p.run_id = %s
                ORDER BY p.deal_id, p.flow_seq, p.scenario_code
            """, (run_id,))
            return cur.fetchall()