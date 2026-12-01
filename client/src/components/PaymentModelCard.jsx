import { useCallback, useEffect, useState } from 'react'
import apiClient, { getApiErrorMessage } from '../api/client'
import { usePreferences } from '../context/PreferencesContext'
import useRequestScope from '../hooks/useRequestScope'
import { normalizePaymentModel, paymentModelStatusText } from '../utils/paymentModel'
import { formatProbability } from '../utils/transactionDisplay'

export default function PaymentModelCard() {
  const { t, locale, language } = usePreferences()
  const [model, setModel] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const requests = useRequestScope()
  const load = useCallback(async () => {
    const request = requests.begin()
    if (!request) return
    setLoading(true)
    setError(null)
    try {
      const { data } = await apiClient.get('/api/payment-model-info', { signal: request.signal })
      const next = normalizePaymentModel(data)
      if (request.isCurrent()) setModel(next)
    } catch (failure) {
      if (request.isCurrent()) { setModel(null); setError(failure) }
    } finally {
      if (request.isCurrent()) setLoading(false)
      request.finish()
    }
  }, [requests])
  useEffect(() => { void load() }, [load])
  return <section className="ui-card p-5 sm:p-6" aria-busy={loading}>
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 className="text-lg font-bold">{t('Payment AI', 'भुगतान AI')}</h2><p className="text-muted mt-1 text-xs">{t('A separate model for verified Razorpay payment details', 'सत्यापित Razorpay भुगतान की जानकारी के लिए अलग मॉडल')}</p></div>
      <span className="status-badge">{loading ? t('Checking…', 'जाँच जारी…') : paymentModelStatusText(model?.status, t)}</span>
    </div>
    {loading ? <p className="text-muted mt-4 text-sm" role="status">{t('Checking the payment model. A sleeping service may take about a minute to start.', 'भुगतान मॉडल की जाँच हो रही है। बंद सेवा शुरू होने में करीब एक मिनट लग सकता है।')}</p>
      : error ? <p className="notice notice-warning mt-4 text-sm" role="alert">{getApiErrorMessage(error, t('Payment AI readiness could not be checked. Do not assume a payment has been scored.', 'भुगतान AI की स्थिति जाँची नहीं जा सकी। भुगतान का स्कोर बना है, ऐसा न मानें।'), language)}</p>
        : model?.ready ? <>
          <p className="text-muted mt-4 text-sm">{t('This account has an activated payment model. Unsupported or incomplete payments still need manual review. A score does not block or refund a payment.', 'इस खाते का भुगतान मॉडल चालू है। असमर्थित या अधूरे भुगतान की मैन्युअल समीक्षा अभी भी ज़रूरी है। स्कोर से भुगतान रुकता या वापस नहीं होता।')}</p>
          <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[[t('Version', 'संस्करण'), model.model_version], [t('Threshold', 'निर्णय सीमा'), formatProbability(model.threshold, locale)], ['Precision', formatProbability(model.metrics?.precision, locale)], ['Recall', formatProbability(model.metrics?.recall, locale)]].map(([label, value]) => <div key={label}><dt className="text-muted text-xs">{label}</dt><dd className="mt-1 break-words font-semibold">{value}</dd></div>)}
          </dl>
        </> : <p className="notice notice-warning mt-4 text-sm">{model?.status === 'untrained'
          ? t('No labelled payment dataset has been supplied, so this model is untrained. Actual payments are saved without a probability and need manual review. The dataset model below still scores compatible CSV and historical samples.', 'लेबल वाला भुगतान डेटा नहीं दिया गया है, इसलिए यह मॉडल प्रशिक्षित नहीं है। असली भुगतान बिना संभावना के सहेजे जाते हैं और मैन्युअल समीक्षा चाहिए। नीचे का डेटासेट मॉडल सही CSV और पुराने नमूनों का स्कोर बनाता है।')
          : t('Payment AI is not ready for this account. Payments without a valid model score need manual review. The historical dataset model is separate.', 'इस खाते के लिए भुगतान AI तैयार नहीं है। सही मॉडल स्कोर के बिना भुगतान की मैन्युअल समीक्षा ज़रूरी है। पुराने डेटासेट का मॉडल अलग है।')}</p>}
    {!loading && <button className="ui-button mt-4 text-sm" type="button" onClick={load}>{t('Check payment model', 'भुगतान मॉडल जाँचें')}</button>}
  </section>
}
