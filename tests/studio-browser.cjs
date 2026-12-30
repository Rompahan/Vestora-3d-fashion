// Optional integration test. Use an isolated VESTORA_DATA_DIR and a production build.
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')

async function run() {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'vestora-photos-'))
  console.log(folder)
  const browser = await chromium.launch({ args: ['--enable-unsafe-swiftshader', '--use-angle=swiftshader'] })
  try {
    const page = await browser.newPage({ viewport: { width: 1300, height: 860 } })
    page.setDefaultTimeout(180000)
    let jobs = 0
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    page.on('console', msg => {
      if (msg.type() === 'error' && msg.text().includes('Shader Error')) errors.push(msg.text())
    })
    page.on('request', req => {
      if (req.method() === 'POST' && req.url().includes('/api/jobs/')) jobs++
    })
    await page.route('https://**', route => route.abort())
    await page.goto('http://127.0.0.1:8235/app/')
    const click = name => page.getByRole('button', { name, exact: true }).click()
    const snapshot = async (name, size) => {
      const count = jobs
      const start = Date.now()
      await click('Photo render')
      const save = page.getByRole('link', { name: 'Save PNG' })
      const [download] = await Promise.all([page.waitForEvent('download'), save.click()])
      const file = path.join(folder, name + '.png')
      await download.saveAs(file)
      const bytes = fs.readFileSync(file)
      assert.equal(bytes.toString('ascii', 1, 4), 'PNG')
      assert.equal(Math.max(bytes.readUInt32BE(16), bytes.readUInt32BE(20)), size)
      assert.ok(bytes.length > 30000, 'Unexpectedly small render')
      assert.equal(jobs, count, 'Rendering submitted a new Blender job')
      console.log(name, Date.now() - start, 'ms', bytes.length, 'bytes')
      await click('Interactive 3D')
    }
    for (const name of ['T-shirt', 'Hoodie', 'Jacket']) {
      await click(name === 'T-shirt' ? 'Generate Body' : name)
      await page.getByText('Fitted to avatar.', { exact: true }).waitFor()
      await click('Fit pose')
      await click('Relax arms')
      await click('Portrait')
      await snapshot(name, 1600)
      await click('Fit map')
      await page.getByText('Body gap · mm').waitFor()
      assert.equal(await page.getByText('Photo render', { exact: true }).count(), 0)
      await click('Fit map')
    }
    await click('Photo render')
    await click('Cancel')
    await click('Front')
    await page.setViewportSize({ width: 390, height: 844 })
    await click('Full screen')
    await snapshot('mobile', 1024)
    assert.equal(jobs, 4)
    assert.deepEqual(errors, [])
    console.log('PASS: interactive, map, PNG, cancellation and mobile')
  } finally {
    await browser.close()
  }
}
run().catch(error => { console.error(error); process.exitCode = 1 })
