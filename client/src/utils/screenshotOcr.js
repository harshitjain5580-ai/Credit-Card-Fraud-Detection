const MAX_BYTES = 5 * 1024 * 1024
const MAX_PIXELS = 16_000_000
const MAX_DURATION_MS = 120_000
let activeJob = null

const abortError = () => new DOMException('Reading cancelled.', 'AbortError')

export async function validateScreenshot(file) {
  if (!file || file.size <= 0 || file.size > MAX_BYTES) throw new Error('Choose an image up to 5 MB.')
  const bytes = new Uint8Array(await file.slice(0, 12).arrayBuffer())
  const png = [137, 80, 78, 71, 13, 10, 26, 10].every((byte, index) => bytes[index] === byte)
  const jpeg = bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255
  const webp = String.fromCharCode(...bytes.slice(0, 4)) === 'RIFF' && String.fromCharCode(...bytes.slice(8, 12)) === 'WEBP'
  if (!png && !jpeg && !webp) throw new Error('Choose a valid PNG, JPEG or WebP image.')
  const bitmap = await createImageBitmap(file)
  try {
    if (!bitmap.width || !bitmap.height || bitmap.width * bitmap.height > MAX_PIXELS || Math.max(bitmap.width, bitmap.height) > 8000) {
      throw new Error('Choose an image with at most 16 million pixels and 8000 pixels per side.')
    }
  } finally {
    bitmap.close()
  }
}

// Each job owns its worker. Cancel, timeout, navigation and successful completion
// all release it; screenshots and recognized text are never persisted or sent.
export async function recognizeScreenshot(file, { signal, onProgress = () => {}, language = 'eng' } = {}) {
  if (signal?.aborted) throw abortError()
  if (!['eng', 'eng+hin'].includes(language)) throw new Error('Unsupported OCR language.')
  if (activeJob) throw new Error('The previous reader is still closing. Try again shortly.')
  const job = {}
  activeJob = job
  let worker
  let stopped = false
  let timer
  let rejectStopped
  const interrupted = new Promise((_, reject) => { rejectStopped = reject })
  const terminate = () => {
    if (worker) {
      const current = worker
      worker = null
      Promise.resolve(current.terminate()).catch(() => {})
      // A terminated recognition promise need not settle in the OCR library.
      if (activeJob === job) activeJob = null
    }
  }
  const stop = error => {
    if (stopped) return
    stopped = true
    terminate()
    rejectStopped(error)
  }
  const onAbort = () => stop(abortError())
  signal?.addEventListener('abort', onAbort, { once: true })
  timer = setTimeout(() => stop(new Error('Reading timed out. Try a smaller screenshot.')), MAX_DURATION_MS)
  const operation = (async () => {
    try {
      await validateScreenshot(file)
      if (stopped) return
      const { createWorker } = await import('tesseract.js')
      if (stopped) return
      const assetBase = new URL(`${import.meta.env.BASE_URL}ocr/`, window.location.href).href
      worker = await createWorker(language, 1, {
        workerPath: `${assetBase}worker.min.js`,
        corePath: `${assetBase}core`,
        langPath: `${assetBase}lang`,
        workerBlobURL: false,
        cacheMethod: 'none',
        logger: update => { if (!stopped) onProgress(update) },
        errorHandler: () => stop(new Error('The text reader could not finish.')),
      })
      // createWorker exposes its handle only after initialization. If cancelled
      // during language loading, release it as soon as that handle is available.
      if (stopped) return
      const result = await worker.recognize(file)
      return { text: result.data.text || '', confidence: result.data.confidence ?? null }
    } finally {
      terminate()
      if (activeJob === job) activeJob = null
    }
  })()
  try {
    return await Promise.race([operation, interrupted])
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', onAbort)
    terminate()
  }
}
