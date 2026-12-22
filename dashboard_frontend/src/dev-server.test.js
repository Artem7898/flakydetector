import {test} from 'node:test'
import assert from 'node:assert/strict'

test('the dev server stays on the configured local API and allowed UI port', async () => {
  delete process.env.FLAKY_DEV_API_PORT
  const load = async key => (await import(`../vite.config.js?${key}`)).default.server
  const defaults = await load('default')
  assert.equal(defaults.host, '127.0.0.1')
  assert.equal(defaults.port, 3000)
  assert.equal(defaults.strictPort, true)
  assert.equal(defaults.proxy['/api'].target, 'http://127.0.0.1:8001')
  process.env.FLAKY_DEV_API_PORT = '8012'
  assert.equal((await load('custom')).proxy['/api'].target, 'http://127.0.0.1:8012')
  process.env.FLAKY_DEV_API_PORT = 'not-a-number'
  await assert.rejects(load('invalid'), /TCP port/)
})
