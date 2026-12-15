import json
import os
from datetime import date
import numpy as np
import pandas as pd
from pathlib import Path
from rich.console import Console
from rich.progress import Progress, BarColumn, TextColumn, TimeElapsedColumn, TaskProgressColumn

console = Console()


def market_snapshot():
    root = Path(os.environ.get("MARKET_DIR", Path(__file__).resolve().parents[1] / "infrastructure/devops/apps/market"))
    as_of = date.fromisoformat(json.loads((root / "curve.json").read_text())["report_date"])
    history = json.loads((root / "rates.json").read_text())["CBKEY1M"]
    last = max(history, key=lambda r: date.fromisoformat(r["from"]))
    if date.fromisoformat(last["from"]) > as_of:
        raise ValueError("future key rate in market snapshot")
    return as_of.isoformat(), last["value"]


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

PROFILES = {
    "light": {
        "discriminators": {"SIMPLE": 1.0},
        "term_years": (0.08, 1.0),
        "interest_periods": {"ENDDATE": 1.0},
        "regular_periods": {"1Y": 1.0},
        "has_float": False,
        "float_share": 0.0,
        "simple_enddate_share": 1.0,
        "cf_per_deal": 2.2,
    },
    "balanced": {
        "discriminators": {"ANN": 0.30, "RGM": 0.10, "SIMPLE": 0.60},
        "term_years": (0.08, 15.0),
        "interest_periods": {"1Y": 0.5, "ENDDATE": 0.5},
        "regular_periods": {"1Y": 0.5, "3M": 0.3, "1M": 0.2},
        "has_float": True,
        "float_share": 0.2,
        "simple_enddate_share": 0.5,
        "cf_per_deal": 12,
    },
    "heavy": {
        "discriminators": {"ANN": 0.40, "RGM": 0.20, "SIMPLE": 0.40},
        "term_years": (0.08, 40.0),
        "interest_periods": {"1M": 0.3, "3M": 0.3, "6M": 0.2, "1Y": 0.2},
        "regular_periods": {"1M": 0.3, "3M": 0.3, "6M": 0.2, "1Y": 0.2},
        "has_float": True,
        "float_share": 0.4,
        "simple_enddate_share": 0.3,
        "cf_per_deal": 430,
    },
}

DAY_CONVENTIONS = ["ACT/ACT", "ACT/ACT ISDA", "ACT/365"]


def generate_deals(count: int, profile: str, report_date: str, output_path: Path, seed: int = 42) -> Path:
    as_of, key_rate = market_snapshot()
    if report_date != as_of:
        raise ValueError("report date does not match market snapshot")
    rng = np.random.default_rng(seed)
    prof = PROFILES[profile]
    est_cf = int(count * prof["cf_per_deal"])
    est_pv = est_cf * 7

    console.print(f"[bold]Generating {count:,} deals[/bold]")
    console.print(f"[dim]Profile: {profile} | Report date: {report_date}[/dim]")
    console.print(f"[dim]Estimate: ~{est_cf:,} cashflow rows, ~{est_pv:,} PV rows[/dim]\n")

    batch_size = 100_000

    with Progress(
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TextColumn("|"),
        TimeElapsedColumn(),
        transient=True,
    ) as progress:
        task = progress.add_task("Generating...", total=count)
        for start in range(0, count, batch_size):
            n = min(batch_size, count - start)
            df = _generate_batch(rng, n, start, prof, report_date, key_rate)
            df.to_csv(
                output_path,
                mode='a' if start > 0 else 'w',
                header=(start == 0),
                index=False,
                sep=';',
                encoding='utf-8',
            )
            progress.update(task, advance=n)

    size_mb = output_path.stat().st_size / (1024 * 1024)
    console.print(f"\n[green]Done: {output_path} ({size_mb:.1f} MB, {count:,} deals)[/green]")
    return output_path


def _generate_batch(rng, n, start_idx, prof, report_date, key_rate):
    base_ts = np.datetime64(report_date)
    deal_ids = np.arange(start_idx + 1, start_idx + n + 1)

    disc_names = list(prof["discriminators"].keys())
    disc_probs = np.array(list(prof["discriminators"].values()))
    disc_probs = disc_probs / disc_probs.sum()
    discriminators = rng.choice(disc_names, size=n, p=disc_probs)

    ann_mask = discriminators == "ANN"
    rgm_mask = discriminators == "RGM"
    simple_mask = discriminators == "SIMPLE"

    currency_ids = np.full(n, "RUB")
    principal = rng.uniform(100_000, 10_000_000, size=n)

    days_before = rng.integers(365, 365 * 3, size=n)
    deal_dttms = base_ts - days_before.astype('timedelta64[D]')

    term_min, term_max = prof["term_years"]
    term_days = rng.uniform(term_min * 365, term_max * 365, size=n).astype(int)
    maturity_dttms = deal_dttms + term_days.astype('timedelta64[D]')

    expired = maturity_dttms <= base_ts
    if expired.any():
        extra = rng.integers(30, 365, size=int(expired.sum()))
        maturity_dttms[expired] = base_ts + extra.astype('timedelta64[D]')

    deal_dttm_strs = deal_dttms.astype(str)
    maturity_dttm_strs = maturity_dttms.astype(str)

    if prof.get("has_float"):
        fs = prof.get("float_share", 0.2)
        rate_types = rng.choice(["FIXED", "FLOAT"], size=n, p=[1 - fs, fs])
    else:
        rate_types = np.full(n, "FIXED")
    float_mask = rate_types == "FLOAT"

    interest_rates = rng.uniform(0.05, 0.20, size=n)
    day_conventions = rng.choice(DAY_CONVENTIONS, size=n)

    reg_p = prof.get("regular_periods", {"1M": 1.0})
    reg_names = list(reg_p.keys())
    reg_probs = np.array(list(reg_p.values()))
    reg_probs = reg_probs / reg_probs.sum()
    reg_choices = rng.choice(reg_names, size=n, p=reg_probs)
    reg_days = rng.integers(1, 28, size=n).astype(str)

    ann_rgm = ann_mask | rgm_mask
    regular_start = np.where(ann_rgm, deal_dttm_strs, "")
    regular_period = np.where(ann_rgm, reg_choices, "")
    regular_day = np.where(ann_rgm, reg_days, "")

    int_p = prof.get("interest_periods", {"1Y": 1.0})
    int_names = list(int_p.keys())
    int_probs = np.array(list(int_p.values()))
    int_probs = int_probs / int_probs.sum()
    int_choices = rng.choice(int_names, size=n, p=int_probs)
    int_days = rng.integers(1, 28, size=n).astype(str)

    enddate_share = prof.get("simple_enddate_share", 0.5)
    simple_has_rule = simple_mask & (rng.random(n) > enddate_share) & (int_choices != "ENDDATE")

    int_start = np.where(simple_has_rule, deal_dttm_strs, "")
    int_period = np.where(simple_has_rule, int_choices, "")
    int_day = np.where(simple_has_rule, int_days, "")

    base_indicator = np.where(float_mask, "CBKEY1M", "")
    base_indicator_rate = np.where(float_mask, str(key_rate), "")

    empty = np.full(n, "", dtype=object)
    data = {
        "report_dttm": np.full(n, report_date),
        "discriminator": discriminators,
        "deal_id": deal_ids,
        "currency_id": currency_ids,
        "start_principal_amt": np.round(principal, 2),
        "current_principal_amt": np.round(principal, 2),
        "deal_dttm": deal_dttm_strs,
        "maturity_dttm": maturity_dttm_strs,
        "rate_type_cd": rate_types,
        "interest_rate": np.round(interest_rates, 6),
        "base_indicator_rate": base_indicator_rate,
        "base_indicator": base_indicator,
        "interest_payment_rule_start_dttm": int_start,
        "interest_payment_rule_period_cd": int_period,
        "interest_payment_rule_day_num": int_day,
        "day_convention_cd": day_conventions,
        "regular_payment_rule_start_dttm": regular_start,
        "regular_payment_rule_period_cd": regular_period,
        "regular_payment_rule_day_num": regular_day,
        "repricing_rule_start_dttm": empty.copy(),
        "repricing_rule_period_cd": empty.copy(),
        "repricing_rule_day_num": empty.copy(),
        "accrued_interest": empty.copy(),
        "product": empty.copy(),
        "behavior_model_cd": empty.copy(),
        "interest_payment": empty.copy(),
        "principal_payment": empty.copy(),
        "repricing_dttm_schedule": empty.copy(),
        "repricing_dttm_rate_schedule": empty.copy(),
        "repricing_dttm_rate_schedule_fixed": empty.copy(),
        "cap_limit_interest_rate": empty.copy(),
        "floor_limit_interest_rate": empty.copy(),
        "sub_rate_type_cd": empty.copy(),
        "sub_interest_rate": empty.copy(),
        "sub_float_indicator": empty.copy(),
        "sub_payment_rule_period_cd": empty.copy(),
        "sub_payment_rule_day_num": empty.copy(),
        "sub_payment_rule_start_dttm": empty.copy(),
        "sub_repricing_rule_start_dttm": empty.copy(),
        "sub_repricing_rule_period_cd": empty.copy(),
        "sub_repricing_rule_day_num": empty.copy(),
        "sub_cap_limit_interest_rate": empty.copy(),
        "sub_floor_limit_interest_rate": empty.copy(),
        "sub_coeff_index": empty.copy(),
        "deal_report_dttm": np.full(n, report_date),
        "sub_repricing_rule_first_event_flg": empty.copy(),
        "indicator_lag_cd": empty.copy(),
        "sub_indicator_lag_cd": empty.copy(),
    }
    return pd.DataFrame(data)[TARGET_COLUMNS]