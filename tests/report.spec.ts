import {expect,test} from '@playwright/test'

test('keyboard, stale run, failed import, filtered downloads and paging',async({page})=>{
 const first='00000000-0000-0000-0000-000000000001'
 const second='00000000-0000-0000-0000-000000000002'
 await page.route('**/v1/runs/**',async route=>{
  const url=new URL(route.request().url())
  if(url.pathname.includes(first))return route.fulfill({status:202,json:{state:'reporting'}})
  if(url.pathname.endsWith('/summary'))return route.fulfill({json:{revision:'abc',import_status:'failed',summary:{deals:1,rows:2,totals:[{currency:'643',scenario:'base',bucket:'all',npv:'10.00',delta:'0.00'}]}}})
  if(url.pathname.endsWith('/export'))return route.fulfill({body:'test',headers:{'content-disposition':'attachment; filename=test.'+url.searchParams.get('format')}})
  const next=url.searchParams.has('cursor')&&url.searchParams.get('cursor')
  return route.fulfill({json:{revision:'abc',next:next?'':'more',rows:[{deal:'1',sequence:1,date:'2026-01-01',currency:'643',event:next?'close':'principal',scenario:'base',amount:'10.00',pv:'9.00',balance:'0'}]}})
 })
 await page.goto('/?run='+first)
 await expect(page.getByText('Публикуем отчёт…')).toBeVisible()
 await page.getByText('Открыть по UUID').click()
 const input=page.getByLabel('Идентификатор запуска')
 await input.fill(second)
 await input.press('Enter')
 await expect(page.getByText(/импорт не удался/)).toBeVisible()
 await page.getByRole('button',{name:'Далее'}).click()
 await expect(page.getByText('close',{exact:true})).toBeVisible()
 await page.getByLabel('Сделка',{exact:true}).fill('1')
 await page.getByRole('button',{name:'Применить'}).click()
 for(const format of ['csv','xlsx']){
  const link=page.getByRole('link',{name:new RegExp(format,'i')})
  await expect(link).toHaveAttribute('href',new RegExp('revision=abc&deal=1&format='+format))
  const pending=page.waitForEvent('download')
  await link.click()
  expect((await pending).suggestedFilename()).toBe('test.'+format)
 }
})

test('live SIMPLE report through nginx',async({page})=>{
 const url=process.env.REPORT_TEST_URL
 test.skip(!url,'Set REPORT_TEST_URL to a completed 1.5M SIMPLE run')
 await page.goto(url!)
 await expect(page.getByText(/Готово · 1500000 сделок/)).toBeVisible({timeout:15000})
 await expect(page.locator('section').first().locator('tbody tr')).toHaveCount(28)
 const details=page.locator('section').last()
 await expect(details.locator('tbody tr')).toHaveCount(50,{timeout:15000})
 await page.getByRole('button',{name:'Далее'}).click()
 await expect(page.getByText(/Страница 2/)).toBeVisible({timeout:15000})
 await page.getByLabel('Сделка',{exact:true}).fill('1')
 await page.getByRole('button',{name:'Применить'}).click()
 await expect(details.locator('tbody tr')).toHaveCount(14,{timeout:15000})
})
