import logging
import pandas as pd
from pathlib import Path
from typing import List, Any, Optional

# Настраиваем логгер для этого модуля
logger = logging.getLogger(__name__)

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


def prepare_deals_file(input_path: Path, output_path: Path, sheet_name: str = "тестовые сделки МАИ") -> Path:
    """
    Читает Excel, очищает, преобразует типы и сохраняет в CSV, готовый для data-prep.
    """
    logger.info(f"Чтение файла: {input_path} (лист: '{sheet_name}')")

    try:
        df = pd.read_excel(input_path, sheet_name=sheet_name)
    except Exception as e:
        raise RuntimeError(f"Ошибка чтения Excel: {e}")

    logger.info(f"Загружено строк: {len(df)}, колонок: {len(df.columns)}")

    # 1. Чистим имена колонок
    df.columns = [str(c).strip() for c in df.columns]

    # 2. Выкидываем мусор и безымянные колонки
    drop_cols = [c for c in df.columns if c in GARBAGE_COLUMNS or str(c).startswith("Unnamed")]
    if drop_cols:
        logger.debug(f"Удалены мусорные колонки: {drop_cols}")
        df = df.drop(columns=drop_cols, errors="ignore")

    # 3. Убираем дубликаты имён (страховка)
    if df.columns.duplicated().any():
        dupes = df.columns[df.columns.duplicated()].tolist()
        logger.warning(f"Обнаружены дубликаты колонок, оставлены первые: {dupes}")
        df = df.loc[:, ~df.columns.duplicated()]

    # 4. Оставляем только целевые, недостающие добавляем пустыми
    for col in TARGET_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    df = df[TARGET_COLUMNS].copy()

    # 5. Преобразование дат
    for col in DATE_COLUMNS:
        df[col] = df[col].map(_parse_date)
    for col in LIST_DATE_COLUMNS:
        df[col] = df[col].map(_parse_date_list)
    for col in LIST_PAIR_COLUMNS:
        df[col] = df[col].map(_parse_pair_list)

    # 6. Целочисленные колонки
    for col in INT_COLUMNS:
        df[col] = df[col].map(_format_int)

    # 7. Заполнение пустот и финальная сборка
    df = df.fillna("")
    df = df[TARGET_COLUMNS]

    # 8. Сохранение
    df.to_csv(output_path, index=False, sep=";", encoding="utf-8")
    logger.info(f"Файл успешно подготовлен и сохранен: {output_path} ({output_path.stat().st_size / 1024:.1f} KiB)")

    return output_path