import { expect, test } from '@playwright/test'

const id = '00000000-0000-0000-0000-000000000001'
const info = {
  runs: [[id, 'test', 'succeeded', '51', '2022-08-31', '2022-09-01']],
  limits: { ordinary: 10000000, million: 10000000, dense: 10000000 },
  storage: {
    free: 82 * 2 ** 30,
    reserve: 30 * 2 ** 30,
    cost: { ordinary: 131072, million: 4096, dense: 2097152 },
  },
  date: '2022-08-31',
  tables: ['public.cp_runs', 'curated', 'quarantine', 'default.report_payments'],
}

test('launch uses generator and opens the run returned for this snapshot', async ({ page }) => {
  await page.route('**/dashboard/runs*', (route) => route.fulfill({ json: info }))
  await page.route('**/dashboard/curves', (route) => route.fulfill({ status: 503, json: {} }))
  await page.route('**/dashboard/generate', (route) => {
    expect(route.request().postDataJSON()).toEqual({ profile: 'ordinary', deals: 51 })
    return route.fulfill({ status: 202, json: { snapshot: 'test' } })
  })
  await page.route('**/v1/runs/**', (route) => route.fulfill({ status: 202, json: { state: 'reporting' } }))
  await page.goto('/')
  await page.getByRole('spinbutton').fill('51')
  const lookup = page.waitForRequest('**/dashboard/runs?snapshot=test')
  await page.getByRole('button', { name: 'Запустить расчёт' }).click()
  await lookup
  await expect(page).toHaveURL('/?run=' + id)
  await expect(page.getByText('Публикуем отчёт…')).toBeVisible()
})

test('run filter and pagination are preserved across stores', async ({ page }) => {
  await page.route('**/dashboard/runs', (route) => route.fulfill({ json: info }))
  await page.route('**/dashboard/table?*', (route) => {
    const q = new URL(route.request().url()).searchParams
    expect(q.get('run')).toBe(id)
    return route.fulfill({
      json: {
        columns: ['deal'],
        rows: [[q.get('name') + '-' + q.get('offset')]],
        more: q.get('offset') === '0',
      },
    })
  })
  await page.goto('/?view=tables&run=' + id)
  await page.getByText('Далее').click()
  await expect(page.getByText('curated-50')).toBeVisible()
  await page.getByLabel('Таблица', { exact: true }).selectOption('default.report_payments')
  await expect(page.getByText('default.report_payments-0')).toBeVisible()
  await expect(page.getByText('Назад')).toBeDisabled()
})

test('10M short deals fit, dense deals require more disk', async ({ page }) => {
  await page.route('**/dashboard/runs', (route) => route.fulfill({ json: info }))
  await page.route('**/dashboard/curves', (route) => route.fulfill({ status: 503, json: {} }))
  await page.goto('/')
  const level = page.getByLabel('Сложность')
  await level.selectOption({ label: 'Простой' })
  const count = page.getByRole('spinbutton')
  await count.fill('10000000')
  await expect(count).toHaveAttribute('max', '10000000')
  const submit = page.getByRole('button', { name: 'Запустить расчёт' })
  await expect(submit).toBeEnabled()
  await level.selectOption({ label: 'Максимальный' })
  await expect(submit).toBeDisabled()
  await expect(page.getByRole('alert')).toContainText('Недостаточно места')
})

test('report picker scopes identical deal numbers by run', async ({ page }) => {
  const next = id.slice(0, -1) + '2'
  const runs = [...info.runs, [next, 'mai60-check', 'succeeded', '59', '2022-08-31', '2022-09-02']]
  await page.route('**/dashboard/runs', (route) => route.fulfill({ json: { ...info, runs } }))
  await page.route('**/dashboard/deals?*', (route) =>
    route.fulfill({
      json: { 1: { discriminator: route.request().url().includes(next) ? 1 : 3, interest_rate: 0.07 } },
    }),
  )
  await page.route('**/v1/runs/**', (route) =>
    route.fulfill({
      json: route.request().url().endsWith('/summary')
        ? { revision: 'r', import_status: 'active', summary: { rows: 1, deals: 1, totals: [] } }
        : {
            revision: 'r',
            rows: [{ deal: '1', sequence: 1, event: 'interest', amount: '1', pv: '1', balance: '0' }],
          },
    }),
  )
  await page.goto('/?view=report')
  const picker = page.getByLabel('Запуск / портфель')
  await picker.selectOption(id)
  await expect(page.locator('.deal-info b')).toHaveText('SIMPLE')
  await page.getByLabel('Поиск портфеля').fill('МАИ')
  await picker.selectOption(next)
  await expect(page.locator('.deal-info b')).toHaveText('Аннуитет')
  await expect(page.getByText('К таблицам')).toHaveAttribute('href', '?view=tables&run=' + next)
  await page.goBack()
  await expect(page.locator('.deal-info b')).toHaveText('SIMPLE')
})
