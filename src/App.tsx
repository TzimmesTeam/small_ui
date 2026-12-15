import { save } from './Market'
import { Picker, Deal, useCards, type Run } from './Portfolio'
import { useEffect, useState } from 'react'

type Total = { currency: string; scenario: string; bucket: string; npv: string; delta: string }
type Report = {
  revision: string
  import_status: string
  summary: { deals: number; rows: number; totals: Total[] }
}
type Page = { revision: string; rows: Record<string, string>[]; next: string }
const labels: Record<string, string> = {
  base: 'Базовый',
  parallel_up: 'Параллельный ↑',
  parallel_down: 'Параллельный ↓',
  steepener: 'Рост наклона',
  flattener: 'Снижение наклона',
  short_up: 'Короткие ↑',
  short_down: 'Короткие ↓',
}
const operations: Record<string, string> = {
  interest: 'Выплата процентов',
  principal: 'Погашение или изменение основного долга',
  prepayment: 'Досрочное погашение',
  close: 'Закрытие сделки',
  repricing: 'Пересмотр ставки',
  subsidy: 'Выплата субсидии',
  subsidy_repricing: 'Пересмотр ставки субсидии',
  time_bucket_end: 'Граница временного интервала',
}
const currency: Record<string, string> = { '643': 'RUB', '840': 'USD', '978': 'EUR', '156': 'CNY' }
const money = (value: string) => (value ? value.replace(/(\d)(?=(\d{3})+\.)/g, '$1 ').replace('.', ',') : '—')
const importLabels: Record<string, string> = {
  active: 'импорт завершён',
  pending: 'идёт импорт',
  failed: 'импорт не удался, повтор запланирован',
  disabled: 'отключён',
  unavailable: 'статус недоступен',
}
const unique = (values: string[]) => [...new Set(values)]
export default function App({
  run,
  runs,
  change,
  problem,
}: {
  run: string
  runs: Run[]
  change: (id: string) => void
  problem: string
}) {
  const selected = runs.find((r) => r[0] === run)
  return (
    <div className="work">
      <h1>Отчёт по портфелю</h1>
      <form className="selection" onSubmit={(e) => e.preventDefault()}>
        <Picker runs={runs} id={run} change={change} />
        {run && <a href={'?view=tables&run=' + encodeURIComponent(run)}>К таблицам</a>}
      </form>
      {problem && <p role="alert">{problem}</p>}
      {selected && (
        <p className="snapshot">
          {selected[1]} · Отчётная дата {selected[4]?.split('-').reverse().join('.')}
        </p>
      )}
      <details className="lookup">
        <summary>Открыть по UUID</summary>
        <form
          className="search"
          key={run}
          onSubmit={(e) => {
            e.preventDefault()
            change(String(new FormData(e.currentTarget).get('run')).trim())
          }}
        >
          <label>
            Идентификатор запуска
            <input name="run" required pattern="[0-9a-fA-F-]{36}" defaultValue={run} />
          </label>
          <button>Открыть отчёт</button>
        </form>
      </details>
      {run ? <Result key={run} id={run} /> : <p>Выберите запуск для просмотра отчёта.</p>}
    </div>
  )
}

function Result({ id }: { id: string }) {
  const root = '/v1/runs/' + encodeURIComponent(id)
  const [report, setReport] = useState<Report>()
  const [message, setMessage] = useState('Загрузка отчёта…')
  const [retry, refresh] = useState(0)
  const [failed, setFailed] = useState(false)
  const [bucket, setBucket] = useState('all')
  useEffect(() => {
    const controller = new AbortController()
    let timer: number
    async function load() {
      try {
        const response = await fetch(root + '/summary', { signal: controller.signal })
        const data = await response.json().catch(() => ({}))
        if (controller.signal.aborted) return
        if (response.status === 202) {
          setMessage(data.state === 'reporting' ? 'Публикуем отчёт…' : 'Идёт расчёт: ' + data.state)
          timer = window.setTimeout(load, 1500)
        } else if (response.ok && data.summary) {
          setReport(data)
          if (['pending', 'failed', 'unavailable'].includes(data.import_status))
            timer = window.setTimeout(load, data.import_status === 'pending' ? 4000 : 30000)
        } else throw new Error(data.error || data.state || 'Отчёт недоступен')
      } catch (error) {
        if (!controller.signal.aborted) {
          setFailed(true)
          setMessage(String(error))
        }
      }
    }
    setFailed(false)
    load()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [root, retry])
  if (!report)
    return (
      <section role="status">
        {message} {failed && <button onClick={() => refresh(retry + 1)}>Повторить</button>}
      </section>
    )
  const { summary, revision } = report
  const currencies = unique(summary.totals.map((item) => item.currency))
  return (
    <>
      <section>
        <div className="heading">
          <h2>Стоимость портфеля</h2>
          <span role="status">
            Готово · {summary.deals} сделок · {summary.rows.toLocaleString('ru')} строк
          </span>
        </div>
        <div className="heading">
          <label>
            Срок
            <select value={bucket} onChange={(event) => setBucket(event.target.value)}>
              {unique(summary.totals.map((item) => item.bucket))
                .sort((left, right) =>
                  left === 'all'
                    ? -1
                    : right === 'all'
                      ? 1
                      : left === '1d'
                        ? -1
                        : right === '1d'
                          ? 1
                          : parseInt(left) - parseInt(right),
                )
                .map((value) => (
                  <option key={value} value={value}>
                    {value === 'all' ? 'Все сроки' : value}
                  </option>
                ))}
            </select>
          </label>
          <small>
            Версия {revision.slice(0, 12)} · ClickHouse ·{' '}
            {importLabels[report.import_status] || report.import_status}
          </small>
        </div>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Валюта</th>
                <th>Сценарий</th>
                <th>NPV</th>
                <th>Δ NPV к базе</th>
              </tr>
            </thead>
            <tbody>
              {summary.totals
                .filter((item) => item.bucket === bucket)
                .map((item) => (
                  <tr key={item.currency + item.scenario}>
                    <td>{currency[item.currency] || item.currency}</td>
                    <td>{labels[item.scenario] || item.scenario}</td>
                    <td>{money(item.npv)}</td>
                    <td className={item.delta.startsWith('-') ? 'loss' : ''}>{money(item.delta)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </section>
      <Details key={revision} root={root} revision={revision} currencies={currencies} />
    </>
  )
}

function Trace({ run, deal, scenario }: { run: string; deal: string; scenario: string }) {
  const [pending, set] = useState(false)
  const [error, fail] = useState('')
  return (
    <>
      <button
        className="trace"
        type="button"
        disabled={pending}
        title="Все начисления и платежи сделки в выбранном сценарии"
        onClick={async () => {
          set(true)
          fail('')
          try {
            const res = await fetch(
              '/dashboard/deal_tracer.csv?' + new URLSearchParams({ run, deal, scenario }),
            )
            if (!res.ok) throw Error((await res.json()).error || 'Не удалось получить журнал')
            save(await res.blob(), 'deal_tracer.csv')
          } catch (e) {
            fail(String(e))
          } finally {
            set(false)
          }
        }}
      >
        {pending ? 'Сверяем…' : '↓ deal_tracer.csv'}
      </button>
      {error && <div role="alert">{error}</div>}
    </>
  )
}

function Details({ root, revision, currencies }: { root: string; revision: string; currencies: string[] }) {
  const run = root.split('/').pop()!
  const initialDeal = new URLSearchParams(location.search).get('deal') || ''
  const [query, setQuery] = useState(
    'revision=' + revision + (initialDeal ? '&deal=' + encodeURIComponent(initialDeal) : ''),
  )
  const [pages, setPages] = useState([''])
  const [page, setPage] = useState<Page>()
  const cards = useCards(page?.rows.map((row) => [run, row.deal]) || [])
  const [error, setError] = useState(false)
  const [attempt, retry] = useState(0)
  const cursor = pages[pages.length - 1]
  useEffect(() => {
    const controller = new AbortController()
    setPage(undefined)
    setError(false)
    fetch(root + '/details?' + query + '&limit=50&cursor=' + encodeURIComponent(cursor), {
      signal: controller.signal,
    })
      .then((response) => response.json())
      .then((data) => {
        if (controller.signal.aborted) return
        if (data.revision !== revision || !data.rows) throw new Error()
        setPage(data)
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true)
      })
    return () => controller.abort()
  }, [root, revision, query, cursor, attempt])
  return (
    <section>
      <div className="heading">
        <h2>Денежные потоки и события</h2>
        <nav>
          {['csv', 'xlsx'].map((format) => (
            <a key={format} href={root + '/export?' + query + '&format=' + format}>
              ↓ {format.toUpperCase()}
            </a>
          ))}
        </nav>
      </div>
      <p className="journal-note">
        Для сверки списаний выберите сделку и один сценарий. Сумма потока повторяется для каждого сценария.
        Пересмотр ставки — техническое событие, значение указано в долях. Выгрузка учитывает применённые
        фильтры.
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          const params = new URLSearchParams({ revision })
          new FormData(event.currentTarget).forEach((value, key) => {
            if (value) params.set(key, String(value))
          })
          setPages([''])
          setQuery(params.toString())
        }}
      >
        <label>
          Сделка
          <input
            defaultValue={initialDeal}
            name="deal"
            inputMode="numeric"
            pattern="[0-9]+"
            placeholder="Все"
          />
        </label>
        <label>
          Валюта
          <select name="currency">
            <option value="">Все</option>
            {currencies.map((code) => (
              <option key={code} value={code}>
                {currency[code] || code}
              </option>
            ))}
          </select>
        </label>
        <label>
          Сценарий
          <select name="scenario">
            <option value="">Все</option>
            {Object.entries(labels).map(([code, text]) => (
              <option key={code} value={code}>
                {text}
              </option>
            ))}
          </select>
        </label>
        <label>
          Дата
          <input type="date" name="date" />
        </label>
        <label>
          Событие
          <input name="event" placeholder="Например, interest" />
        </label>
        <button>Применить</button>
      </form>
      {error ? (
        <p role="alert">
          Данные недоступны. <button onClick={() => retry(attempt + 1)}>Повторить</button>
        </p>
      ) : !page ? (
        <p role="status">Загрузка платежей…</p>
      ) : !page.rows.length ? (
        <p>Нет платежей по выбранным условиям.</p>
      ) : (
        <>
          <div className="scroll">
            <table className="journal">
              <thead>
                <tr>
                  {[
                    'Сделка',
                    'Сценарий',
                    'Дата',
                    'Операция',
                    'Сумма / ставка',
                    'Остаток на конец дня',
                    'PV',
                    'Валюта',
                    'Условия сделки',
                    '№ события',
                    'Дней',
                    'Срок',
                    'Событие',
                  ].map((text) => (
                    <th key={text}>{text}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {page.rows.map((row) => (
                  <tr key={[row.deal, row.sequence, row.scenario].join(':')}>
                    <td>
                      <strong>№ {row.deal}</strong>
                      <br />
                      <Trace run={run} deal={row.deal} scenario={row.scenario} />
                    </td>
                    <td>{labels[row.scenario] || row.scenario}</td>
                    <td>{row.date}</td>
                    <td>{operations[row.event] || '—'}</td>
                    <td>
                      {money(row.amount)}
                      {row.event.includes('repricing') ? ' (доля)' : ''}
                    </td>
                    <td>{money(row.balance)}</td>
                    <td>{money(row.pv)}</td>
                    <td>{currency[row.currency] || row.currency}</td>
                    <td>{cards ? <Deal card={cards[run + '/' + row.deal]} /> : '…'}</td>
                    <td>{row.sequence}</td>
                    <td>{row.days}</td>
                    <td>{row.bucket}</td>
                    <td>{row.event}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <footer>
            <button disabled={pages.length === 1} onClick={() => setPages(pages.slice(0, -1))}>
              Назад
            </button>{' '}
            Страница {pages.length}{' '}
            <button disabled={!page.next} onClick={() => setPages([...pages, page.next])}>
              Далее
            </button>
          </footer>
        </>
      )}
    </section>
  )
}
