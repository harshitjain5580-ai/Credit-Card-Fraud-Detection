// Receipt text is unverified evidence, not the PCA inputs used by the fraud models.
// These deterministic checks explain what to verify; they never authenticate a payment.
export const MAX_RECEIPT_TEXT = 20000

const finding = (code, severity, title, description, titleHi, descriptionHi) => (
  { code, severity, title, description, titleHi, descriptionHi }
)

function normalizeText(value) {
  return String(value ?? '').slice(0, MAX_RECEIPT_TEXT)
    .replace(/[०-९]/g, digit => String(digit.charCodeAt(0) - 0x0966))
    // eslint-disable-next-line no-control-regex -- Remove OCR control characters but retain tabs and newlines.
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, '')
    .replace(/\u00a0/g, ' ')
}

function extractAmounts(text) {
  const pattern = /(₹|INR\b|Rs\b\.?|rupees?\b|रु\.?|रुपये|USD\b|EUR\b|GBP\b|\$|€|£)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)(?![0-9.,])/giu
  const amounts = []
  for (const match of text.matchAll(pattern)) {
    const raw = match[2]
    // Accept common Indian and international grouping, but never guess broken OCR digits.
    if (!/^(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d{1,2})?$/.test(raw)) continue
    const amount = Number(raw.replaceAll(',', ''))
    if (!Number.isFinite(amount) || amount > 1e12) continue
    const marker = match[1]
    const currency = /^(₹|INR|Rs|rupee|रु)/i.test(marker) ? 'INR'
      : /^(EUR|€)$/i.test(marker) ? 'EUR' : /^(GBP|£)$/i.test(marker) ? 'GBP' : marker.toUpperCase()
    const value = { amount: amount.toFixed(2), currency }
    if (!amounts.some(item => item.amount === value.amount && item.currency === currency)) amounts.push(value)
    if (amounts.length === 8) break
  }
  return amounts
}

function extractDate(text) {
  const iso = text.match(/\b(20\d{2})-(\d{2})-(\d{2})\b/)
  const dayFirst = text.match(/\b(\d{1,2})[/-](\d{1,2})[/-](20\d{2})\b/)
  const named = text.match(/\b\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+20\d{2}\b/i)
  if (!iso && !dayFirst) return { text: named?.[0] || null, timestamp: null }
  const match = iso || dayFirst
  // Numeric dates such as 03/04/2026 are locale-ambiguous. Show them without guessing.
  if (!iso && Number(dayFirst[1]) <= 12 && Number(dayFirst[2]) <= 12) return { text: match[0], timestamp: null }
  const [year, month, day] = iso ? [Number(iso[1]), Number(iso[2]), Number(iso[3])]
    : [Number(dayFirst[3]), Number(dayFirst[2]), Number(dayFirst[1])]
  const timestamp = Date.UTC(year, month - 1, day)
  const parsed = new Date(timestamp)
  return { text: match[0], timestamp: parsed.getUTCFullYear() === year && parsed.getUTCMonth() === month - 1 && parsed.getUTCDate() === day ? timestamp : null }
}

function paymentStatus(text) {
  // A "Paid to" recipient label also appears on failed attempts; it is not a status.
  const statusText = text.replace(/(?:^|\n)\s*(?:paid to|sent to|recipient|beneficiary|payee|प्राप्तकर्ता)\s*[:-]?\s*[^\n]*/gi, '\n')
  const negatedSuccess = /\b(?:not\s+(?:(?:yet|been)\s+)*(?:success(?:ful)?|completed|paid|received|sent)|no\s+payment\s+(?:received|sent))\b|भुगतान\s+(?:सफल\s+नहीं|नहीं\s+(?:हुआ|मिला))|(?:पैसे|राशि)\s+(?:प्राप्त\s+नहीं|नहीं\s+(?:मिले|मिली))/gi
  // Remove the whole negated phrase before looking for a positive status. A receipt
  // saying "not paid" must not become a successful payment just because it says "paid".
  const positiveText = statusText.replace(negatedSuccess, '')
  const failed = positiveText !== statusText || /\b(?:failed|declined|unsuccessful|cancelled|canceled)\b|असफल|अस्वीकार|रद्द/i.test(statusText)
  const pending = /\b(?:pending|processing|in progress|awaiting confirmation)\b|लंबित|प्रक्रिया में/i.test(statusText)
  const positive = /\b(?:success|successful|completed|paid|payment received|payment sent|transfer complete)\b|भुगतान सफल|सफलतापूर्वक|भुगतान हो गया/i.test(positiveText)
  if ([positive, failed, pending].filter(Boolean).length > 1) return 'conflicting'
  return failed ? 'failed' : pending ? 'pending' : positive ? 'successful' : 'unknown'
}

export function analyzeScreenshotText(value, { ocrConfidence = null, now = new Date() } = {}) {
  const original = String(value ?? '')
  const text = normalizeText(original)
  const confidence = typeof ocrConfidence === 'number' && Number.isFinite(ocrConfidence)
    ? Math.max(0, Math.min(100, ocrConfidence)) : null
  const readable = (text.match(/[\p{L}\p{N}]/gu) || []).length >= 15
  const amounts = extractAmounts(text)
  const date = extractDate(text)
  const status = paymentStatus(text)
  // Require a numeric part so status labels such as "Transaction successful" are not IDs.
  const referenceIds = [...text.matchAll(/(?:\b(?:UTR|RRN|(?:UPI\s+)?(?:transaction|reference|ref)\s*(?:ID|number|no\.?)?)|लेन-देन\s*(?:आईडी|संख्या))\s*[:#-]?\s*([A-Z0-9][A-Z0-9-]{7,39})\b/gi)]
    .map(match => match[1]).filter((id, index, all) => /\d/.test(id) && all.indexOf(id) === index).slice(0, 5)
  const recipient = text.match(/(?:^|\n)\s*(?:paid to|sent to|recipient|beneficiary|payee|प्राप्तकर्ता)\s*[:-]?\s*([^\n]{2,100})/i)?.[1]?.trim() || null
  const provider = text.match(/\b(PhonePe|Google Pay|GPay|Paytm|BHIM|Razorpay|PayPal|Amazon Pay)\b/i)?.[0] || null
  const method = /\bUPI\b|PhonePe|Google Pay|GPay|Paytm|BHIM|यूपीआई/i.test(text) ? 'upi'
    : /\b(?:card|visa|mastercard|amex|credit|debit)\b|कार्ड/i.test(text) ? 'card'
      : /\b(?:NEFT|IMPS|RTGS|bank transfer|bank account)\b|बैंक/i.test(text) ? 'bank_transfer' : 'unknown'
  const findings = []
  // Receipts usually omit a timezone; a one-day allowance avoids flagging midnight rollovers.
  const futureDateLimit = new Date(now).getTime() + 86400000
  if (!readable || (confidence !== null && confidence < 55)) findings.push(finding('low_readability', 'info', 'Text needs checking', 'Too little text or low OCR confidence. Correct the extracted text or choose a clearer screenshot.', 'टेक्स्ट जाँचें', 'टेक्स्ट कम या अस्पष्ट है। निकाले गए टेक्स्ट को सुधारें या साफ़ स्क्रीनशॉट चुनें।'))
  if (status === 'failed' || status === 'pending') findings.push(finding('payment_not_complete', 'warning', 'Payment is not shown as complete', 'The text shows a failed, cancelled or pending payment. This is not proof that the recipient received money, and does not by itself prove fraud.', 'भुगतान पूरा नहीं दिखता', 'टेक्स्ट में भुगतान असफल, रद्द या लंबित है। इससे पैसे मिलने या धोखाधड़ी का प्रमाण नहीं मिलता।'))
  if (status === 'conflicting') findings.push(finding('conflicting_status', 'warning', 'Different payment states appear', 'The text contains more than one payment state. Check whether it includes an older attempt, a refund or an OCR mistake.', 'भुगतान की अलग-अलग स्थितियाँ हैं', 'टेक्स्ट में एक से अधिक स्थितियाँ हैं। पुराना प्रयास, रिफंड या टेक्स्ट पढ़ने की गलती हो सकती है।'))
  if (/\b(?:mock|demo|sample|test payment|test receipt|test mode|simulation|not a real payment|no money (?:was |is )?transferred)\b|नमूना भुगतान|टेस्ट मोड/i.test(text)) findings.push(finding('test_marker', 'warning', 'Test or sample wording detected', 'The image includes test/sample or no-money-transferred wording. Do not treat it as confirmation of a real transfer.', 'टेस्ट या नमूना टेक्स्ट मिला', 'तस्वीर में टेस्ट, नमूने या पैसे ट्रांसफ़र न होने का उल्लेख है। इसे असली भुगतान की पुष्टि न मानें।'))
  if (date.timestamp !== null && date.timestamp > futureDateLimit) findings.push(finding('future_date', 'warning', 'The date is more than one day ahead', 'The detected date is more than one day ahead of the current time. Check the original image, device date and OCR text.', 'तारीख एक दिन से ज़्यादा आगे है', 'मिली तारीख वर्तमान समय से एक दिन से ज़्यादा आगे है। असली तस्वीर, डिवाइस की तारीख और टेक्स्ट जाँचें।'))
  if (amounts.length > 1) findings.push(finding('multiple_amounts', 'info', 'Several amounts detected', 'A receipt or statement can contain a balance, fee or multiple transactions. Confirm which amount belongs to this payment.', 'कई राशियाँ मिलीं', 'रसीद या स्टेटमेंट में बैलेंस, शुल्क या कई भुगतान हो सकते हैं। सही भुगतान की राशि मिलाएँ।'))
  if (!amounts.length) findings.push(finding('amount_missing', 'info', 'Amount not detected', 'No clearly formatted currency amount was found. Check the image and extracted text.', 'राशि नहीं मिली', 'मुद्रा के साथ साफ़ राशि नहीं मिली। तस्वीर और निकाला गया टेक्स्ट जाँचें।'))
  if (!referenceIds.length) findings.push(finding('reference_missing', 'info', 'Reference not detected', 'No labelled transaction reference was read. It may be cropped or unreadable; its absence does not prove fraud.', 'रेफरेंस नहीं मिला', 'लेन-देन का रेफरेंस नहीं पढ़ा गया। वह कटा या अस्पष्ट हो सकता है; इससे धोखाधड़ी साबित नहीं होती।'))
  if (!findings.length) findings.push(finding('text_consistent', 'info', 'No obvious text inconsistency found', 'The visible details appear consistent. An edited screenshot can still look consistent; confirm the payment in your own bank or provider account.', 'टेक्स्ट में स्पष्ट विरोध नहीं मिला', 'दिखने वाली जानकारी मेल खाती है। संपादित तस्वीर भी ऐसी लग सकती है; अपने बैंक या भुगतान खाते में पुष्टि करें।'))
  return {
    verdict: 'needs_verification',
    summaryCode: !readable ? 'insufficient_text' : findings.some(item => item.severity === 'warning') ? 'warning_signs' : 'no_obvious_flags',
    textQuality: { confidence, readable, truncated: original.length > MAX_RECEIPT_TEXT },
    details: { amount: amounts[0]?.amount || null, currency: amounts[0]?.currency || null, paymentStatus: status, referenceIds, dateText: date.text, recipient, paymentMethod: method, provider },
    findings,
    checks: [
      { code: 'own_record', label: 'Check the credit/debit in your own bank or payment-provider account.', labelHi: 'अपने बैंक या भुगतान खाते में पैसे आने या कटने की जाँच करें।' },
      { code: 'match_details', label: 'Match the amount, recipient, date and reference against the original transaction record.', labelHi: 'राशि, प्राप्तकर्ता, तारीख और रेफरेंस को असली रिकॉर्ड से मिलाएँ।' },
      { code: 'independent_check', label: 'Use your trusted banking app; do not follow links or payment instructions in the screenshot.', labelHi: 'अपना भरोसेमंद बैंकिंग ऐप खोलें; स्क्रीनशॉट के लिंक या भुगतान निर्देशों पर न चलें।' },
    ],
    modelAssessment: { status: 'unsupported_input', modelNames: ['XGBoost', 'Random Forest'] },
  }
}
