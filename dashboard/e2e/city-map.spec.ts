import { expect, test, type Page } from '@playwright/test'

const cities = [
  { city: 'berlin', count: 120, lat: 52.52, lon: 13.405 },
  { city: 'hamburg', count: 60, lat: 53.55, lon: 9.99 },
  { city: 'potsdam', count: 2, lat: 52.3906, lon: 13.0645 },
]
const berlin = {
  city: 'berlin', count: 2, min: 50123, max: 90000,
  medianLow: 60123, medianHigh: 80000, avgLow: 60123, avgHigh: 80000,
  ranges: [
    { title: 'Engineer', company: 'A', low: 50123, high: 70000, url: 'https://example.org/job' },
    { title: 'Designer', company: 'B', low: 70123, high: 90000 },
  ],
}

// Navigate client-side so the browser controls the city fixtures, not SSR.
test.beforeEach(async ({ page }) => {
  await page.route('**/api/stats/by-city', route => route.fulfill({ json: cities }))
  await page.route('**/api/stats/city-detail?*', route => {
    const city = new URL(route.request().url()).searchParams.get('city')
    return route.fulfill({ json: city === 'berlin' ? berlin : { city, count: 0, salaries: [] } })
  })
  await page.goto('/')
  await page.waitForFunction(() => '__vue_app__' in (document.querySelector('#__nuxt') ?? {}))
  await page.locator('a.browser-frame').click()
  await page.getByRole('button', { name: 'map', exact: true }).click()
  await expect(page.locator('[data-city]')).toHaveCount(cities.length)
})

async function pin(page: Page, city: string) {
  const marker = page.locator(`[data-city="${city}"]`)
  await marker.scrollIntoViewIfNeeded()
  const box = await marker.boundingBox()
  if (!box) throw new Error(`Missing marker for ${city}`)
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 }
}

test('nearby pins and visible stems select the right city, never empty sky', async ({ page }) => {
  const potsdam = await pin(page, 'potsdam')
  const berlinPin = await pin(page, 'berlin')
  await page.mouse.move(potsdam.x, potsdam.y - 36)
  await expect(page.getByRole('tooltip')).toHaveCount(0)
  await page.mouse.move(potsdam.x, potsdam.y)
  await expect(page.getByRole('tooltip')).toHaveText(/potsdam · 2 jobs/i)
  await page.mouse.click(potsdam.x, potsdam.y)
  const panel = page.getByRole('complementary', { name: 'City statistics' })
  await expect(panel).toContainText('No qualifying')
  await page.mouse.click(berlinPin.x, berlinPin.y + 35)
  await expect(panel).toContainText('120 active jobs')
  await expect(panel).toContainText('Based on 2 of 120 jobs')
  await expect(panel).toContainText('€60,123–€80,000')
  await expect(panel.getByRole('link')).toHaveAttribute('href', 'https://example.org/job')
  await page.getByRole('button', { name: 'Next job' }).click()
  await expect(panel).toContainText('Designer')
  await page.getByRole('button', { name: 'Previous job' }).click()
  await expect(panel).toContainText('Engineer')
  await page.mouse.click(berlinPin.x, berlinPin.y)
  await expect(panel).not.toContainText('Engineer')
})

test('switching cities clears the previous salary and ignores late responses', async ({ page }) => {
  const held = Promise.withResolvers<void>()
  await page.route('**/city-detail?city=hamburg', async route => {
    await held.promise
    await route.fulfill({ json: { ...berlin, city: 'hamburg' } })
  })
  const select = page.getByLabel('Choose city')
  const panel = page.getByRole('complementary', { name: 'City statistics' })
  await select.selectOption({ index: 1 })
  await expect(panel).toContainText('Engineer')
  const done = Promise.race([
    page.waitForResponse('**/city-detail?city=hamburg'),
    page.waitForEvent('requestfailed', r => r.url().endsWith('city-detail?city=hamburg')),
  ])
  const request = page.waitForRequest('**/city-detail?city=hamburg')
  await select.selectOption({ index: 2 })
  await request
  await expect(panel).toContainText('Loading salaries')
  await expect(panel).not.toContainText('Engineer')
  await select.selectOption({ index: 3 })
  await expect(panel).toContainText('No qualifying')
  held.resolve()
  await done
  await expect(panel.getByRole('heading')).toHaveText(/potsdam/i)
  await expect(panel).toContainText('No qualifying')
  await page.getByRole('button', { name: 'growth', exact: true }).click()
  await expect(panel).toHaveCount(0)
})

test('rotation is not a click, zoom and reset keep targets aligned', async ({ page }) => {
  const start = await pin(page, 'berlin')
  await page.mouse.move(start.x, start.y)
  await page.mouse.down()
  await page.mouse.move(start.x + 60, start.y + 15, { steps: 6 })
  await page.mouse.up()
  await expect(page.getByLabel('Close city details')).toHaveCount(0)
  expect((await pin(page, 'berlin')).x).not.toBeCloseTo(start.x)
  await page.getByLabel('Reset map').click()
  expect((await pin(page, 'berlin')).x).toBeCloseTo(start.x)
  await page.getByLabel('Zoom in').click()
  const zoomed = await pin(page, 'potsdam')
  await page.mouse.click(zoomed.x, zoomed.y)
  await expect(page.getByRole('heading', { name: /potsdam/i })).toBeVisible()
})

test('fullscreen keeps pins aligned and failed requests can be retried', async ({ page }) => {
  await page.route('**/city-detail?city=berlin', route => route.fulfill({ status: 400 }), { times: 1 })
  await page.getByLabel('Enter fullscreen').click()
  await expect(page.getByLabel('Exit fullscreen')).toBeVisible()
  const point = await pin(page, 'berlin')
  await page.mouse.click(point.x, point.y)
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByRole('link', { name: 'Engineer' })).toBeVisible()
  await page.getByLabel('Exit fullscreen').click()
  await expect(page.getByLabel('Enter fullscreen')).toBeVisible()
})

test.describe('touch', () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } })
  test('tapping a small city opens stats below the map', async ({ page }) => {
    const point = await pin(page, 'potsdam')
    await page.touchscreen.tap(point.x, point.y)
    await expect(page.getByRole('heading', { name: /potsdam/i })).toBeInViewport()
    await page.getByLabel('Close city details').tap()
    await expect(page.getByLabel('Close city details')).toHaveCount(0)
  })
})
