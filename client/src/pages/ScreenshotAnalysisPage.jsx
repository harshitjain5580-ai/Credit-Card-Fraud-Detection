import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import ReceiptUpload from '../components/ReceiptUpload'
import ReceiptAnalysisResults from '../components/ReceiptAnalysisResults'
import { usePreferences } from '../context/PreferencesContext'
import { analyzeScreenshotText } from '../utils/screenshotAnalysis'
import { recognizeScreenshot } from '../utils/screenshotOcr'

const MAX_IMAGE_BYTES = 5 * 1024 * 1024
const MAX_TEXT_LENGTH = 20000
const IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp'])

export default function ScreenshotAnalysisPage() {
  const { t, language } = usePreferences()
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState('')
  const [inputKey, setInputKey] = useState(0)
  const [ocrLanguage, setOcrLanguage] = useState(language === 'hi' ? 'eng+hin' : 'eng')
  const [text, setText] = useState('')
  const [ocrConfidence, setOcrConfidence] = useState(null)
  const [truncated, setTruncated] = useState(false)
  const [analysis, setAnalysis] = useState(null)
  const [busy, setBusy] = useState(false)
  const [progress, setProgress] = useState(0)
  const [error, setError] = useState(null)
  const [cancelled, setCancelled] = useState(false)
  const work = useRef({ controller: null, generation: 0, preview: '' })

  useEffect(() => () => {
    // OCR and preview URLs live only for this page; navigating away releases both.
    work.current.generation += 1
    work.current.controller?.abort()
    if (work.current.preview) URL.revokeObjectURL(work.current.preview)
  }, [])

  function stopReading() {
    work.current.generation += 1
    work.current.controller?.abort()
    work.current.controller = null
    setBusy(false)
  }

  function clear() {
    stopReading()
    if (work.current.preview) URL.revokeObjectURL(work.current.preview)
    work.current.preview = ''
    setPreview('')
    setFile(null)
    setInputKey((value) => value + 1)
    setText('')
    setOcrConfidence(null)
    setAnalysis(null)
    setError(null)
    setCancelled(false)
    setTruncated(false)
    setProgress(0)
  }

  function chooseFile(nextFile) {
    clear()
    if (!nextFile) return
    if (!IMAGE_TYPES.has(nextFile.type)) {
      setError(['Choose a PNG, JPEG or WebP image.', 'PNG, JPEG या WebP चित्र चुनें।'])
      return
    }
    if (nextFile.size === 0 || nextFile.size > MAX_IMAGE_BYTES) {
      setError(['Choose a non-empty image smaller than or equal to 5 MB.', 'खाली चित्र न चुनें। चित्र का आकार अधिकतम 5 MB होना चाहिए।'])
      return
    }
    try {
      const nextPreview = URL.createObjectURL(nextFile)
      work.current.preview = nextPreview
      setPreview(nextPreview)
      setFile(nextFile)
    } catch {
      setError(['This image could not be opened. Try another screenshot.', 'यह चित्र खुल नहीं सका। दूसरा स्क्रीनशॉट आज़माएँ।'])
    }
  }

  async function readImage() {
    if (!file || busy) return
    const controller = new AbortController()
    const generation = ++work.current.generation
    work.current.controller = controller
    const isCurrent = () => generation === work.current.generation && !controller.signal.aborted
    setBusy(true)
    setError(null)
    setCancelled(false)
    setProgress(0)
    setAnalysis(null)
    // A failed or cancelled re-scan must not leave the previous OCR result looking current.
    setText('')
    setOcrConfidence(null)
    setTruncated(false)
    try {
      const result = await recognizeScreenshot(file, {
        signal: controller.signal,
        language: ocrLanguage,
        onProgress: (update) => {
          if (isCurrent() && Number.isFinite(update.progress)) setProgress(Math.max(0, Math.min(1, update.progress)))
        },
      })
      if (!isCurrent()) return
      setText(result.text.slice(0, MAX_TEXT_LENGTH))
      setTruncated(result.text.length > MAX_TEXT_LENGTH)
      setOcrConfidence(result.confidence)
      setProgress(1)
    } catch (readError) {
      if (isCurrent() && readError.name !== 'AbortError') {
        setError(['Could not read this image. Try a clearer screenshot or enter the receipt text below.', 'चित्र पढ़ा नहीं जा सका। साफ़ स्क्रीनशॉट आज़माएँ या नीचे रसीद का पाठ लिखें।'])
      }
    } finally {
      if (isCurrent()) {
        setBusy(false)
        work.current.controller = null
      }
    }
  }

  function checkText(event) {
    event.preventDefault()
    setAnalysis(analyzeScreenshotText(text, { ocrConfidence }))
  }

  return (
    <div className="page-stack">
      <header>
        <p className="eyebrow">{t('Receipt workspace', 'रसीद का कार्यक्षेत्र')}</p>
        <h1 className="page-heading">{t('Screenshot review', 'स्क्रीनशॉट समीक्षा')}</h1>
        <p className="text-muted mt-2 max-w-3xl text-sm leading-relaxed">{t('Read a payment screenshot and check its text for warning signs. A screenshot alone cannot prove fraud or confirm a payment.', 'भुगतान के स्क्रीनशॉट का पाठ पढ़ें और चेतावनी संकेत जाँचें। अकेला स्क्रीनशॉट धोखाधड़ी साबित नहीं कर सकता और न ही भुगतान की पुष्टि कर सकता है।')}</p>
      </header>
      <p className="notice notice-warning text-sm" role="note">{t('Image and extracted text stay in this browser and are not saved to your account. Never share a password, PIN or OTP.', 'चित्र और निकाला गया पाठ इसी ब्राउज़र में रहते हैं; आपके खाते में नहीं सहेजे जाते। पासवर्ड, PIN या OTP कभी साझा न करें।')}</p>
      <div className="grid min-w-0 items-start gap-5 xl:grid-cols-2">
        <ReceiptUpload
          file={file}
          preview={preview}
          inputKey={inputKey}
          busy={busy}
          progress={progress}
          ocrLanguage={ocrLanguage}
          onLanguageChange={setOcrLanguage}
          onSelect={chooseFile}
          onRead={readImage}
          onCancel={() => { stopReading(); setCancelled(true) }}
          onClear={clear}
        />
        <form className="ui-card min-w-0 p-5 sm:p-6" onSubmit={checkText}>
          <h2 className="text-xl font-bold">{t('2. Review the text', '2. पाठ की समीक्षा करें')}</h2>
          <p className="text-muted mt-2 text-sm">{t('Text recognition can misread numbers and names. Correct the text before checking it.', 'अक्षर पहचान में संख्या और नाम गलत पढ़े जा सकते हैं। जाँच से पहले पाठ ठीक करें।')}</p>
          <label className="mb-2 mt-4 block text-sm font-semibold" htmlFor="receipt-text">{t('Receipt text', 'रसीद का पाठ')}</label>
          <textarea
            id="receipt-text"
            className="field-input min-h-64 w-full resize-y"
            value={text}
            disabled={busy}
            maxLength={MAX_TEXT_LENGTH}
            spellCheck={false}
            onChange={(event) => {
              setText(event.target.value.slice(0, MAX_TEXT_LENGTH))
              setAnalysis(null)
              // Edited text no longer has the OCR engine's original confidence estimate.
              setOcrConfidence(null)
            }}
          />
          <p className="text-muted mt-2 text-xs">{text.length.toLocaleString()} / {MAX_TEXT_LENGTH.toLocaleString()} {t('characters', 'अक्षर')}</p>
          {truncated && <p className="notice notice-warning mt-3 text-sm">{t('Only the first 20,000 characters are shown. Check that the important receipt details are included.', 'केवल पहले 20,000 अक्षर दिखाए गए हैं। सुनिश्चित करें कि रसीद की ज़रूरी जानकारी शामिल है।')}</p>}
          {error && <p className="notice notice-error mt-3 text-sm" role="alert">{t(...error)}</p>}
          {cancelled && <p className="text-muted mt-3 text-sm" role="status">{t('Reading cancelled. You can try again or clear the image.', 'पढ़ना रद्द किया गया। फिर कोशिश करें या चित्र हटाएँ।')}</p>}
          <button className="ui-button ui-button-primary mt-5" type="submit" disabled={busy || !text.trim()}>{t('Check receipt text', 'रसीद का पाठ जाँचें')}</button>
        </form>
      </div>
      <ReceiptAnalysisResults analysis={analysis} />
      <section className="ui-card p-5 sm:p-6" aria-labelledby="receipt-model-note">
        <h2 id="receipt-model-note" className="font-bold">{t('About the analysis', 'विश्लेषण के बारे में')}</h2>
        <p className="text-muted mt-2 text-sm leading-relaxed">{t('This page uses text recognition and explicit text checks. XGBoost and Random Forest require Time, V1–V28 and Amount from the historical dataset; those features cannot be recovered from a payment screenshot. Neither model scores this image, and no fraud probability is assigned.', 'यह पेज अक्षर पहचान और स्पष्ट पाठ-जाँच का उपयोग करता है। XGBoost और Random Forest को पुराने डेटासेट के Time, V1–V28 और Amount चाहिए; भुगतान के स्क्रीनशॉट से ये फ़ीचर नहीं मिलते। कोई भी मॉडल इस चित्र का स्कोर नहीं बनाता और धोखाधड़ी की संभावना नहीं दी जाती।')}</p>
        <Link className="ui-button mt-4" to="/analyze">{t('Analyse compatible transaction CSV', 'सही कॉलम वाली लेन-देन CSV जाँचें')}</Link>
      </section>
    </div>
  )
}
