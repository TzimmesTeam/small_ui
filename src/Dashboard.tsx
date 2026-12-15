import { useEffect, useState } from 'react'
import { Market, type Curves } from './Market'
import Report from './App'

import { Picker, Deal, useCards, title, type Run } from './Portfolio'
type Info = {
  runs: Run[]
  tables: string[]
  limits: Record<string, number>
  date: string
  storage: { cost: Record<string, number>; reserve: number; free: number }
}
type Grid = { columns: string[]; rows: unknown[][]; more: boolean }
const profiles: Record<string, string> = {
  ordinary: 'Смешанный',
  million: 'SIMPLE',
  heavy: 'Длинные графики',
  annuity: 'Аннуитеты',
  floating: 'Плавающие ставки',
  prepayment: 'Досрочные погашения',
  dense: 'Плотный график',
}
const levels = [
  { name: 'Простой', options: ['million'] },
  { name: 'Средний', options: ['ordinary', 'annuity'] },
  { name: 'Сложный', options: ['floating', 'prepayment', 'heavy'] },
  { name: 'Максимальный', options: ['dense'] },
]
const description: Record<string, string> = {
  million: 'Короткие SIMPLE на 1–3 месяца с выплатой в конце срока.',
  ordinary: 'Смешанные продукты со сроком до 5 лет.',
  annuity: 'Аннуитетные графики со сроком до 5 лет.',
  floating: 'Плавающие ставки с пересмотрами, срок до 5 лет.',
  prepayment: 'Ипотечные аннуитеты с моделью досрочного погашения, срок до 5 лет.',
  heavy: 'Смешанные продукты с длинными графиками до 40 лет.',
  dense: 'Аннуитеты на 39–40 лет с ежемесячными платежами и пересмотрами ставки.',
}
const gib = (bytes: number) => (bytes / 2 ** 30).toLocaleString('ru', { maximumFractionDigits: 1 })
const states: Record<string, string> = {
  waiting: 'В очереди',
  preparing: 'Подготовка',
  running: 'Расчёт',
  reporting: 'Сборка отчёта',
  succeeded: 'Готово',
  failed: 'Ошибка',
  canceled: 'Отменён',
}
const files: Record<string, string> = {
  raw: 'Входной CSV',
  curated: 'Принятые сделки',
  quarantine: 'Отклонённые сделки',
  curves: 'Кривые расчёта',
}
const date = (s: string) => s?.split('-').reverse().join('.')
async function api<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch('/dashboard/' + url, options)
  const data = await res.json().catch(() => null)
  if (!res.ok || !data) throw Error(data?.error || 'Сервис временно недоступен')
  return data
}

function Chart() {
  const [data, set] = useState<Curves>()
  const [error, fail] = useState('')
  useEffect(() => {
    api<Curves>('curves')
      .then(set)
      .catch((e) => fail(e.message))
  }, [])
  if (!data) return <p role="status">{error || 'Загружаем кривые…'}</p>
  return <Market data={data} />
}

function Launch({ info }: { info: Info }) {
  const [profile, choose] = useState('ordinary')
  const [count, setCount] = useState('256')
  const level = levels.find((l) => l.options.includes(profile))!
  const { storage } = info
  const required = storage.reserve + Number(count) * storage.cost[profile]
  const insufficient = required > storage.free
  const capacity = Math.max(
    0,
    Math.min(info.limits[profile], Math.floor((storage.free - storage.reserve) / storage.cost[profile])),
  )
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [snapshot, wait] = useState('')
  useEffect(() => {
    if (!snapshot) return
    let stopped = false,
      timer: number
    const start = Date.now()
    async function poll() {
      try {
        const { runs } = await api<Info>('runs?snapshot=' + encodeURIComponent(snapshot))
        if (stopped) return
        if (runs.length) {
          location.assign('?run=' + runs[0][0])
          return
        }
        if (Date.now() - start > 3600000)
          throw Error('Запуск ещё не зарегистрирован. Проверьте историю и журнал Data Prep для ' + snapshot)
        timer = window.setTimeout(poll, Date.now() - start > 30000 ? 5000 : 1200)
      } catch (e) {
        if (!stopped) {
          setMessage(String(e))
          setBusy(false)
        }
      }
    }
    poll()
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [snapshot])
  return (
    <section className="generator">
      <small>ГЕНЕРАТОР СДЕЛОК</small>
      <h2>Параметры портфеля</h2>
      <form
        className="launch"
        onSubmit={async (e) => {
          e.preventDefault()
          const deals = Number(new FormData(e.currentTarget).get('deals'))
          setBusy(true)
          setMessage('Генерируем портфель и загружаем в S3…')
          try {
            const response = await api<{ snapshot: string }>('generate', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ profile, deals }),
            })
            setMessage('Data Prep проверяет портфель ' + response.snapshot)
            wait(response.snapshot)
          } catch (error) {
            setMessage(String(error))
            setBusy(false)
          }
        }}
      >
        <label>
          Сложность
          <select
            aria-label="Сложность"
            disabled={busy}
            value={level.name}
            onChange={(e) => choose(levels.find((l) => l.name === e.target.value)!.options[0])}
          >
            {levels.map((l) => (
              <option key={l.name}>{l.name}</option>
            ))}
          </select>
        </label>
        <label>
          Профиль портфеля
          <select disabled={busy} value={profile} onChange={(e) => choose(e.target.value)}>
            {level.options.map((p) => (
              <option key={p} value={p}>
                {profiles[p]}
              </option>
            ))}
          </select>
        </label>
        <label>
          Сделок · до {info.limits[profile].toLocaleString('ru')}
          <input
            type="number"
            name="deals"
            required
            min={1}
            max={info.limits[profile]}
            value={count}
            onChange={(e) => setCount(e.target.value)}
            disabled={busy}
          />
        </label>

        <div className="launch-info">
          <strong>{description[profile]}</strong> Оценка с резервом {gib(storage.reserve)} ГиБ —{' '}
          {gib(required)} ГиБ из {gib(storage.free)} ГиБ свободных.
          {insufficient && (
            <div role="alert">
              Недостаточно места. Для этого профиля сейчас доступно до {capacity.toLocaleString('ru')} сделок.
            </div>
          )}
        </div>
        <button className="primary" disabled={busy || insufficient}>
          {busy ? 'Идёт запуск…' : 'Запустить расчёт'}
          <span aria-hidden="true">→</span>
        </button>
      </form>
      {message && <p role="status">{message}</p>}
    </section>
  )
}

function Runs({ info, recent = false }: { info: Info; recent?: boolean }) {
  return (
    <div className="work">
      {recent ? (
        <div className="heading">
          <h2>Последние запуски</h2>
          <a href="?view=runs">Вся история →</a>
        </div>
      ) : (
        <h1>История расчётов</h1>
      )}
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {['Портфель', 'Дата отчёта', 'Сделок', 'Статус', 'Обновлено', 'Данные'].map((c) => (
                <th key={c}>{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(recent ? info.runs.slice(0, 4) : info.runs).map(([id, name, state, count, day, updated]) => (
              <tr key={id}>
                <td>
                  <a href={'?run=' + id} title={name}>
                    {title([id, name, state, count, day, updated]).split(' · ')[0]}
                  </a>
                </td>
                <td>{date(day)}</td>
                <td>{count}</td>
                <td>
                  <span className={'state ' + state}>{states[state] || state}</span>
                </td>
                <td>{new Date(updated).toLocaleString('ru')}</td>
                <td>
                  <a href={'?view=tables&run=' + id}>Таблицы</a>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!info.runs.length && <p>Запусков пока нет</p>}
    </div>
  )
}

function Tables({ info, id, select }: { info: Info; id: string; select: (v: string) => void }) {
  const [name, choose] = useState(id ? 'curated' : 'public.cp_runs')
  const run = id
  const [offset, move] = useState(0)
  const [grid, show] = useState<Grid>()
  const [error, fail] = useState('')
  const [retry, refresh] = useState(0)
  const scoped = !!files[name]
  const current = name === 'public.zimmes_schema_migrations' ? '' : run
  const col = (key: string) => grid?.columns.indexOf(key) ?? -1
  const dealIndex = Math.max(col('deal'), col('deal_id'))
  const rowRun = (row: unknown[]) => current || String(row[col('run_id')] ?? '')
  const direct = name === 'raw' || name === 'curated'
  const describe = dealIndex >= 0 && name !== 'quarantine'
  const cards = useCards(
    !direct && describe && grid ? grid.rows.map((row) => [rowRun(row), String(row[dealIndex])]) : [],
  )
  const selected = info.runs.find((r) => r[0] === current)
  useEffect(() => {
    const controller = new AbortController()
    show(undefined)
    fail('')
    if (scoped && !current) {
      fail('Выберите запуск для просмотра файла')
      return
    }
    api<Grid>('table?' + new URLSearchParams({ name, run: current, offset: String(offset) }), {
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) show(data)
      })
      .catch((e) => {
        if (!controller.signal.aborted) fail(e.message)
      })
    return () => controller.abort()
  }, [name, current, offset, retry, scoped])
  return (
    <div className="work">
      <h1>Таблицы</h1>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          refresh(retry + 1)
        }}
      >
        <label>
          Таблица
          <select
            aria-label="Таблица"
            value={name}
            onChange={(e) => {
              choose(e.target.value)
              move(0)
              if (files[e.target.value] && !run) select(info.runs[0]?.[0] || '')
            }}
          >
            {['S3', 'ClickHouse', 'PostgreSQL'].map((group) => (
              <optgroup key={group} label={group}>
                {info.tables
                  .filter(
                    (t) =>
                      (files[t] ? 'S3' : t.startsWith('default.') ? 'ClickHouse' : 'PostgreSQL') === group,
                  )
                  .map((t) => (
                    <option key={t} value={t}>
                      {files[t] || t}
                    </option>
                  ))}
              </optgroup>
            ))}
          </select>
        </label>
        <Picker
          runs={info.runs}
          id={current}
          disabled={name === 'public.zimmes_schema_migrations'}
          all={!scoped}
          change={(v) => {
            select(v)
            move(0)
          }}
        />
        <button>Обновить</button>
        {current && <a href={'?run=' + current}>К отчёту</a>}
      </form>
      {selected && (
        <p className="snapshot">
          {selected[1]} · Отчётная дата {date(selected[4])}
        </p>
      )}
      {name.startsWith('worker_results.') && (
        <p>
          В режиме Native S3 потоки и PV доступны в отчёте и в default.report_payments. Таблицы воркера могут
          быть пустыми.
        </p>
      )}
      {grid ? (
        <>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  {describe && <th>Сделка и условия</th>}
                  {!current && col('run_id') >= 0 && <th>Портфель</th>}
                  {grid.columns.map((c) => (
                    <th key={c}>{c}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {grid.rows.map((row, i) => (
                  <tr key={i}>
                    {describe && (
                      <td>
                        {rowRun(row) && /^\d+$/.test(String(row[dealIndex])) ? (
                          <a
                            className="deal-link"
                            href={
                              '?run=' +
                              encodeURIComponent(rowRun(row)) +
                              '&deal=' +
                              encodeURIComponent(String(row[dealIndex]))
                            }
                          >
                            № {String(row[dealIndex])} · В отчёт
                          </a>
                        ) : null}
                        {direct ? (
                          <Deal card={Object.fromEntries(grid.columns.map((k, j) => [k, row[j]]))} />
                        ) : cards ? (
                          <Deal card={cards[rowRun(row) + '/' + row[dealIndex]]} />
                        ) : (
                          '…'
                        )}
                      </td>
                    )}
                    {!current && col('run_id') >= 0 && (
                      <td>
                        {info.runs
                          .filter((r) => r[0] === rowRun(row))
                          .map((r) => (
                            <a key={r[0]} href={'?run=' + r[0]}>
                              {title(r)}
                            </a>
                          ))}
                      </td>
                    )}
                    {row.map((v, j) => {
                      const text =
                        typeof v === 'object' && v !== null ? JSON.stringify(v, null, 2) : String(v ?? '—')
                      return (
                        <td key={j}>
                          {text.length > 90 ? (
                            <details>
                              <summary>{text.slice(0, 55)}…</summary>
                              <pre>{text}</pre>
                            </details>
                          ) : (
                            text
                          )}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!grid.rows.length && <p>Нет строк для выбранных условий</p>}
          <footer>
            <button disabled={!offset} onClick={() => move(offset - 50)}>
              Назад
            </button>
            {grid.rows.length > 0 && (
              <span>
                {offset + 1}–{offset + grid.rows.length}
              </span>
            )}
            <button disabled={!grid.more} onClick={() => move(offset + 50)}>
              Далее
            </button>
          </footer>
        </>
      ) : (
        <p role="status">{error || 'Загрузка…'}</p>
      )}
    </div>
  )
}

export default function Dashboard() {
  const params = new URLSearchParams(location.search)
  const [id, setId] = useState(params.get('run') || '')
  useEffect(() => {
    const back = () => setId(new URLSearchParams(location.search).get('run') || '')
    window.addEventListener('popstate', back)
    return () => window.removeEventListener('popstate', back)
  }, [])
  const view = params.get('view') || (id ? 'report' : 'launch')
  function change(value: string) {
    const query = new URLSearchParams({ view })
    if (value) query.set('run', value)
    history.pushState(null, '', '?' + query)
    setId(value)
  }
  const [info, set] = useState<Info>()
  const [error, fail] = useState('')
  useEffect(() => {
    api<Info>('runs')
      .then(set)
      .catch((e) => fail(e.message))
  }, [view])
  return (
    <div className="shell">
      <aside>
        <a href="/" className="brand">
          <svg width="37" height="37" viewBox="0 0 40 40" aria-hidden="true">
            <rect width="40" height="40" rx="11" fill="#bef385" />
            <path d="M9 10h22L15 29h16M9 29l8-10" fill="none" stroke="#092e28" strokeWidth="4" />
          </svg>
          Zimmes
        </a>
        <small>РАБОЧАЯ ОБЛАСТЬ</small>
        <nav className="tabs">
          {Object.entries({ launch: 'Расчёт', runs: 'История', tables: 'Таблицы', report: 'Отчёт' }).map(
            ([key, title]) => (
              <a
                key={key}
                aria-current={view === key ? 'page' : undefined}
                href={
                  '?view=' +
                  key +
                  (id && ['tables', 'report'].includes(key) ? '&run=' + encodeURIComponent(id) : '')
                }
              >
                <svg
                  viewBox="0 0 24 24"
                  width="19"
                  height="19"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.7"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  aria-hidden="true"
                >
                  <path
                    d={
                      (
                        {
                          launch: 'M4 20V4m0 16h16M7 15l4-6 4 3 6-8',
                          runs: 'M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v6l4 2',
                          tables: 'M3 4h18v16H3zM3 9h18M3 14h18M10 9v11',
                          report: 'M5 2h10l4 4v16H5zM9 10h6M9 14h6M9 18h4',
                        } as Record<string, string>
                      )[key]
                    }
                  />
                </svg>
                {title}
              </a>
            ),
          )}
        </nav>
        <div className="side-note">
          <small>МОДУЛЬ IRRBB</small>
          <div>Процентный риск</div>
        </div>
      </aside>
      <main>
        <header>
          <span>
            Аналитика <i>/</i> Банковский портфель
          </span>
          {info && (
            <span>
              Дата оценки <b>{date(info.date)}</b>
            </span>
          )}
        </header>
        {view === 'report' ? (
          <Report run={id} change={change} runs={info?.runs || []} problem={error} />
        ) : !info ? (
          <p role="status">{error || 'Загрузка…'}</p>
        ) : view === 'tables' ? (
          <Tables info={info} id={id} select={change} />
        ) : view === 'runs' ? (
          <Runs info={info} />
        ) : (
          <>
            <div className="page-title">
              <h1>Расчёт портфеля</h1>
              <span>7 сценариев · CF и PV</span>
            </div>
            <div className="desk">
              <Launch info={info} />
              <Chart />
            </div>
            <section className="recent">
              <Runs info={info} recent />
            </section>
          </>
        )}
      </main>
    </div>
  )
}
