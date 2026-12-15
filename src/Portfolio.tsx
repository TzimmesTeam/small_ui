import { useEffect, useState } from 'react'

export type Run = [string, string, string, string, string, string]
export type Card = Record<string, unknown>
const names: Record<string, string> = {
  million: 'SIMPLE',
  ordinary: 'Смешанный',
  heavy: 'Длинные графики',
  annuity: 'Аннуитеты',
  floating: 'Плавающие ставки',
  prepayment: 'Досрочные погашения',
  dense: 'Плотный график',
}
const status: Record<string, string> = {
  waiting: 'В очереди',
  preparing: 'Подготовка',
  running: 'Расчёт',
  reporting: 'Сборка отчёта',
  succeeded: 'Готово',
  failed: 'Ошибка',
  canceled: 'Отменён',
}
export function title([, snapshot, state, count, , updated]: Run) {
  const profile = snapshot.match(/^(?:ui|happy)-([a-z]+)-/i)?.[1]
  const label =
    (profile && names[profile]) ||
    (/^mai\d+-constraints-/.test(snapshot)
      ? 'МАИ с проверкой ограничений'
      : /^mai\d+-main-/.test(snapshot)
        ? 'МАИ исходный'
        : snapshot.replace(/^mai/i, 'МАИ '))
  const time = new Date(updated).toLocaleString('ru', { dateStyle: 'short', timeStyle: 'medium' })
  return [label, Number(count || 0).toLocaleString('ru') + ' сделок', time, status[state] || state].join(
    ' · ',
  )
}
export function Picker({
  runs,
  id,
  change,
  all = false,
  disabled = false,
}: {
  runs: Run[]
  id: string
  change: (v: string) => void
  all?: boolean
  disabled?: boolean
}) {
  const [search, set] = useState('')
  const active = runs.find((r) => r[0] === id)
  const matches = runs.filter((r) =>
    [title(r), r[1], r[0], r[3], r[4], r[4]?.split('-').reverse().join('.')]
      .join(' ')
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  )
  return (
    <>
      <label>
        Поиск портфеля
        <input
          type="search"
          placeholder="МАИ, SIMPLE, дата или имя"
          disabled={disabled}
          value={search}
          onChange={(e) => set(e.target.value)}
        />
      </label>
      <label className="run-picker">
        Запуск / портфель
        <select
          aria-label="Запуск / портфель"
          disabled={disabled}
          value={id}
          onChange={(e) => {
            change(e.target.value)
            set('')
          }}
        >
          <option value="" disabled={!all}>
            {all ? 'Все запуски' : 'Выберите запуск'}
          </option>
          {id && (!active || !matches.includes(active)) && (
            <option value={id} disabled>
              {active ? title(active) : 'Текущий запуск'}
            </option>
          )}
          {matches.map((r) => (
            <option key={r[0]} value={r[0]}>
              {title(r)}
            </option>
          ))}
          {!matches.length && <option disabled>Нет совпадений</option>}
        </select>
      </label>
    </>
  )
}

export function useCards(pairs: string[][]) {
  const [result, set] = useState<{ key: string; cards: Record<string, Card> }>()
  const key = JSON.stringify(pairs)
  useEffect(() => {
    const controller = new AbortController()
    const groups = new Map<string, Set<string>>()
    for (const [run, id] of JSON.parse(key)) {
      if (!run || !/^\d+$/.test(id)) continue
      if (!groups.has(run)) groups.set(run, new Set())
      groups.get(run)!.add(id)
    }
    async function load() {
      const cards: Record<string, Card> = {}
      for (const [run, ids] of groups) {
        try {
          const res = await fetch(
            '/dashboard/deals?' + new URLSearchParams({ run, ids: [...ids].join(',') }),
            { signal: controller.signal },
          )
          if (res.ok)
            for (const [id, card] of Object.entries(await res.json())) cards[run + '/' + id] = card as Card
        } catch {
          if (controller.signal.aborted) return
        }
      }
      if (!controller.signal.aborted) set({ key, cards })
    }
    load()
    return () => controller.abort()
  }, [key])
  return result?.key === key ? result.cards : undefined
}
const products: Record<string, string> = {
  mortgage: 'Ипотека',
  consumer_loans: 'Потребительский кредит',
  car_loans: 'Автокредит',
  loans_corporate: 'Корпоративный кредит',
  deposits_individual: 'Вклад физлица',
  deposits_corporate: 'Депозит юрлица',
}
const kinds: Record<string, string> = { '1': 'Аннуитет', '2': 'RGM', '3': 'SIMPLE', ANN: 'Аннуитет' }
const rates: Record<string, string> = {
  '1': 'Фиксированная',
  '2': 'Плавающая',
  FIXED: 'Фиксированная',
  FLOAT: 'Плавающая',
}
const money: Record<string, string> = { '643': 'RUB', '840': 'USD', '978': 'EUR', '156': 'CNY' }
const day = (v: unknown) =>
  typeof v === 'number' ? new Date(v * 1000).toLocaleDateString('ru', { timeZone: 'UTC' }) : String(v || '—')
export function Deal({ card }: { card?: Card }) {
  if (!card) return <>Нет описания</>
  const kind = String(card.discriminator || '—')
  const ccy = String(card.currency_id || '')
  const rate = card.interest_rate
  const pct =
    rate != null && rate !== ''
      ? Number(rate).toLocaleString('ru', { style: 'percent', maximumFractionDigits: 6 })
      : ''
  const amount = card.current_principal_amt
  return (
    <div className="deal-info">
      <b>
        {[kinds[kind] || kind, products[String(card.product)] || card.product].filter(Boolean).join(' · ')}
      </b>
      <span>
        Долг на отчётную дату ·{' '}
        {amount != null && amount !== ''
          ? Number(amount).toLocaleString('ru', { maximumFractionDigits: 8 })
          : '—'}{' '}
        {money[ccy] || ccy} · до {day(card.maturity_dttm)}
      </span>
      <span>
        {rates[String(card.rate_type_cd)] || card.rate_type_cd?.toString()} {pct}
        {!!card.sub_rate_type_cd && ' · Субсидия'}
      </span>
    </div>
  )
}
