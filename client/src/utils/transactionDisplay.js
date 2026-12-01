export function riskText(risk, t) {
  return ({ LOW: t('LOW', 'कम'), MEDIUM: t('MEDIUM', 'मध्यम'), HIGH: t('HIGH', 'उच्च'), UNSCORED: t('UNSCORED', 'स्कोर नहीं') })[risk] || t('UNSCORED', 'स्कोर नहीं')
}
export function formatTime(value, locale) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }).format(date)
}
export function formatAmount(amount, currency, locale) {
  try { return new Intl.NumberFormat(locale, { style: 'currency', currency: String(currency || 'usd').toUpperCase() }).format(amount) }
  catch { return Number(amount || 0).toFixed(2) + ' ' + String(currency || 'usd').toUpperCase() }
}
export function formatProbability(value, locale) {
  return value === null || value === undefined || !Number.isFinite(Number(value)) ? '—' : new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 1 }).format(value)
}
export function sourceText(source, t, paymentMode) {
  if (source === 'mock') return t('Test payment', 'टेस्ट भुगतान')
  if (source === 'razorpay') return paymentMode === 'test' ? t('Razorpay (test)', 'Razorpay (टेस्ट)') : paymentMode === 'live' ? t('Razorpay (live)', 'Razorpay (असली)') : 'Razorpay'
  if (source === 'stripe') return t('Stripe (legacy)', 'Stripe (पुराना)')
  return t('Simulated', 'सिमुलेटेड')
}
export function statusText(status, t) {
  return status === 'pending_review' ? t('Pending review', 'समीक्षा बाकी') : t('Scored', 'स्कोर किया गया')
}

export function scoringReasonText(item, t) {
  if (item.scoringStatus !== 'pending_review') return ''
  if (item.scoringReason === 'mock_payment') return t('Test payment — no money moved; manual review only', 'टेस्ट भुगतान — पैसे नहीं कटे; केवल मैन्युअल समीक्षा')
  if (item.scoringReason === 'model_unavailable') return t('Model unavailable — needs manual review', 'मॉडल उपलब्ध नहीं — मैन्युअल समीक्षा ज़रूरी है')
  if (item.scoringReason === 'unsupported_payment_features') return t('Payment details cannot be scored by this model — needs manual review', 'इस मॉडल से भुगतान की जानकारी का स्कोर नहीं बन सकता — मैन्युअल समीक्षा ज़रूरी है')
  if (item.scoringReason === 'payment_model_untrained') return t('Payment AI is untrained — needs labelled payment data and manual review', 'भुगतान AI प्रशिक्षित नहीं है — लेबल वाला भुगतान डेटा और मैन्युअल समीक्षा ज़रूरी है')
  if (item.scoringReason === 'payment_model_disabled') return t('Payment AI is not activated — needs manual review', 'भुगतान AI चालू नहीं है — मैन्युअल समीक्षा ज़रूरी है')
  if (item.scoringReason === 'payment_model_scope_mismatch') return t('No model trained for this account — needs manual review', 'इस खाते के लिए प्रशिक्षित मॉडल नहीं है — मैन्युअल समीक्षा ज़रूरी है')
  if (item.scoringReason === 'payment_model_expired') return t('Payment model needs retraining — needs manual review', 'भुगतान मॉडल को फिर प्रशिक्षण चाहिए — मैन्युअल समीक्षा ज़रूरी है')
  if (item.scoringReason === 'payment_model_unsupported_features') return t('Payment is outside the model’s supported data — needs manual review', 'भुगतान मॉडल के समर्थित डेटा से बाहर है — मैन्युअल समीक्षा ज़रूरी है')
  if (item.scoringReason === 'payment_model_invalid') return t('Payment model failed validation — needs manual review', 'भुगतान मॉडल की जाँच सफल नहीं हुई — मैन्युअल समीक्षा ज़रूरी है')
  if (item.scoringReason === 'payment_model_unavailable') return t('Payment model unavailable — needs manual review', 'भुगतान मॉडल उपलब्ध नहीं है — मैन्युअल समीक्षा ज़रूरी है')
  return t('No model score — needs manual review', 'मॉडल स्कोर नहीं है — मैन्युअल समीक्षा ज़रूरी है')
}
