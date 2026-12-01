import Icon from './Icon'
import { usePreferences } from '../context/PreferencesContext'

export default function ReceiptUpload({ file, preview, inputKey, busy, progress, ocrLanguage, onLanguageChange, onSelect, onRead, onCancel, onClear }) {
  const { t } = usePreferences()

  return (
    <section className="ui-card min-w-0 p-5 sm:p-6" aria-labelledby="receipt-upload-title" aria-busy={busy}>
      <h2 className="text-xl font-bold" id="receipt-upload-title">{t('1. Choose a receipt', '1. भुगतान की रसीद चुनें')}</h2>
      <p className="text-muted mt-2 text-sm">{t('Use a clear UPI, bank or card payment screenshot. PNG, JPEG or WebP, up to 5 MB.', 'UPI, बैंक या कार्ड भुगतान का साफ़ स्क्रीनशॉट चुनें। PNG, JPEG या WebP, अधिकतम 5 MB।')}</p>
      <div className="batch-upload mt-5 flex min-w-0 flex-col items-center gap-3 rounded-2xl border border-dashed p-5 text-center">
        <span className="accent-icon"><Icon name="receipt" size={30} /></span>
        <input
          key={inputKey}
          id="receipt-image"
          className="peer sr-only"
          type="file"
          accept="image/png,image/jpeg,image/webp"
          aria-describedby="receipt-image-guidance"
          disabled={busy}
          onChange={(event) => onSelect(event.target.files?.[0] || null)}
        />
        <label className="ui-button cursor-pointer peer-focus-visible:outline-2 peer-focus-visible:outline-offset-4" htmlFor="receipt-image">
          {t('Choose screenshot', 'स्क्रीनशॉट चुनें')}
        </label>
        <p className="text-muted max-w-full break-all text-xs">{file?.name || t('No image selected', 'कोई चित्र नहीं चुना गया')}</p>
        <p className="text-muted text-xs" id="receipt-image-guidance">{t('Do not include passwords, PINs, OTPs or full card numbers.', 'पासवर्ड, PIN, OTP या पूरा कार्ड नंबर शामिल न करें।')}</p>
      </div>
      {preview && (
        <div className="mt-4 overflow-hidden rounded-xl border p-2" style={{ borderColor: 'var(--border)' }}>
          <img src={preview} alt={t('Selected payment receipt', 'चुनी हुई भुगतान रसीद')} className="mx-auto max-h-80 max-w-full object-contain" />
        </div>
      )}
      <label htmlFor="receipt-ocr-language" className="mb-2 mt-5 block text-sm font-semibold">{t('Text in the screenshot', 'स्क्रीनशॉट की भाषा')}</label>
      <select id="receipt-ocr-language" className="field-input w-full" value={ocrLanguage} disabled={busy} onChange={(event) => onLanguageChange(event.target.value)}>
        <option value="eng">{t('English', 'अंग्रेज़ी')}</option>
        <option value="eng+hin">{t('English and Hindi', 'अंग्रेज़ी और हिन्दी')}</option>
      </select>
      <p className="text-muted mt-2 text-xs">{t('The first scan downloads the text-reading files and can take a moment.', 'पहली जाँच में अक्षर पढ़ने की फ़ाइलें डाउनलोड होती हैं और थोड़ा समय लग सकता है।')}</p>
      <div className="mt-5 flex flex-wrap gap-3">
        <button className="ui-button ui-button-primary" type="button" disabled={busy || !file} onClick={onRead}>
          <Icon name="receipt" size={18} />{busy ? t('Reading screenshot…', 'स्क्रीनशॉट पढ़ा जा रहा है…') : t('Read screenshot', 'स्क्रीनशॉट पढ़ें')}
        </button>
        {busy && <button className="ui-button" type="button" onClick={onCancel}>{t('Cancel', 'रद्द करें')}</button>}
        <button className="ui-button" type="button" onClick={onClear}>{t('Clear', 'हटाएँ')}</button>
      </div>
      {busy && (
        <div className="mt-4" role="status" aria-live="polite">
          <label htmlFor="receipt-read-progress" className="text-muted text-sm">{t('Reading progress', 'पढ़ने की प्रगति')} {Math.round(progress * 100)}%</label>
          <progress id="receipt-read-progress" className="mt-2 block h-2 w-full" value={progress} max={1} />
        </div>
      )}
    </section>
  )
}
