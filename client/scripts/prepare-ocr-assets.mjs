import { copyFile, mkdir } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const root = dirname(dirname(fileURLToPath(import.meta.url)))
const destination = join(root, 'public', 'ocr')
const packageRoot = name => dirname(require.resolve(`${name}/package.json`))

// Ship the engine and language files with our site: receipt images never need a
// third-party OCR service or a runtime CDN. npm's lockfile pins these assets.
for (const directory of ['', 'core', 'lang', 'licenses']) {
  await mkdir(join(destination, directory), { recursive: true })
}
const engine = packageRoot('tesseract.js')
const core = packageRoot('tesseract.js-core')
await copyFile(join(engine, 'dist', 'worker.min.js'), join(destination, 'worker.min.js'))
await copyFile(join(engine, 'LICENSE.md'), join(destination, 'licenses', 'tesseract.js.txt'))
await copyFile(join(core, 'LICENSE'), join(destination, 'licenses', 'tesseract.js-core.txt'))
for (const variant of ['lstm', 'simd-lstm', 'relaxedsimd-lstm']) {
  for (const suffix of ['wasm', 'wasm.js']) {
    const filename = `tesseract-core-${variant}.${suffix}`
    await copyFile(join(core, filename), join(destination, 'core', filename))
  }
}
for (const language of ['eng', 'hin']) {
  const data = packageRoot(`@tesseract.js-data/${language}`)
  await copyFile(join(data, '4.0.0_best_int', `${language}.traineddata.gz`), join(destination, 'lang', `${language}.traineddata.gz`))
  // Preserve the data packages' licensing metadata and upstream provenance.
  await copyFile(join(data, 'README.md'), join(destination, 'licenses', `${language}-data-README.md`))
  await copyFile(join(data, 'package.json'), join(destination, 'licenses', `${language}-data-package.json`))
}
console.log('Prepared local English and Hindi OCR assets.')
