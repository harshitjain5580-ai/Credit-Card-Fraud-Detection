const statuses = new Set(['untrained', 'disabled', 'invalid', 'scope_mismatch', 'expired', 'unsupported_features', 'ready', 'unavailable'])

export function normalizePaymentModel(data) {
  if (!data || !statuses.has(data.status)) throw new Error('Invalid payment model response.')
  const thresholdValid = typeof data.threshold === 'number' && Number.isFinite(data.threshold) && data.threshold > 0 && data.threshold < 1
  const ready = data.status === 'ready' && data.ready === true && thresholdValid &&
    typeof data.model_version === 'string' && Boolean(data.model_version) &&
    data.supported_currency === 'INR' && Array.isArray(data.supported_methods) && data.supported_methods.length > 0
  if (data.status === 'ready' && !ready) throw new Error('Incomplete payment model readiness response.')
  return { ...data, ready, metrics: ready ? data.metrics : null, model_version: ready ? data.model_version : null }
}

export function paymentModelStatusText(status, t) {
  const labels = {
    untrained: ['Untrained', 'प्रशिक्षित नहीं'],
    disabled: ['Not activated', 'चालू नहीं किया गया'],
    invalid: ['Model needs attention', 'मॉडल की जाँच ज़रूरी है'],
    scope_mismatch: ['Not trained for this account', 'इस खाते के लिए प्रशिक्षित नहीं'],
    expired: ['Retraining needed', 'फिर से प्रशिक्षण ज़रूरी है'],
    unsupported_features: ['Payment details not supported', 'भुगतान की जानकारी समर्थित नहीं है'],
    ready: ['Ready', 'तैयार'],
    unavailable: ['Unavailable', 'उपलब्ध नहीं'],
  }
  return t(...(labels[status] || labels.unavailable))
}

export function hasPaymentScore(item) {
  return item?.scoringStatus === 'scored' && typeof item.fraudProbability === 'number' &&
    Number.isFinite(item.fraudProbability) && item.fraudProbability >= 0 && item.fraudProbability <= 1
}
