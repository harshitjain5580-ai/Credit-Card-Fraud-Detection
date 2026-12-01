import test from 'node:test'
import assert from 'node:assert/strict'
import { recognizeScreenshot, validateScreenshot } from '../src/utils/screenshotOcr.js'

const png = () => new Blob([Uint8Array.from([137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 0])], { type: 'image/png' })

test('OCR rejects empty, oversized and spoofed images before decoding', async () => {
  await assert.rejects(validateScreenshot(new Blob([])), /5 MB/)
  await assert.rejects(validateScreenshot({ size: 5 * 1024 * 1024 + 1 }), /5 MB/)
  await assert.rejects(validateScreenshot(new Blob(['<svg>not a png</svg>'], { type: 'image/png' })), /valid PNG/)
})

test('OCR releases decoded image resources on accepted and oversized dimensions', async t => {
  let closed = 0
  const previous = globalThis.createImageBitmap
  t.after(() => { if (previous) globalThis.createImageBitmap = previous; else delete globalThis.createImageBitmap })
  globalThis.createImageBitmap = async () => ({ width: 1100, height: 850, close() { closed++ } })
  await validateScreenshot(png())
  assert.equal(closed, 1)
  globalThis.createImageBitmap = async () => ({ width: 8000, height: 8000, close() { closed++ } })
  await assert.rejects(validateScreenshot(png()), /16 million pixels/)
  assert.equal(closed, 2)
})

test('OCR fails immediately for an already cancelled job or unsupported language', async () => {
  const controller = new AbortController()
  controller.abort()
  await assert.rejects(recognizeScreenshot(png(), { signal: controller.signal }), { name: 'AbortError' })
  await assert.rejects(recognizeScreenshot(png(), { language: '../../invalid' }), /Unsupported OCR language/)
})
