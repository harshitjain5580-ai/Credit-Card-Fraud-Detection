import { usePreferences } from '../context/PreferencesContext'

export default function ReceiptAnalysisResults({ analysis }) {
  const { t } = usePreferences()
  if (!analysis) return null

  const { details, findings, checks } = analysis
  const unknown = t('Not found in text', 'पाठ में नहीं मिला')
  const statuses = {
    successful: t('Successful (receipt text)', 'सफल (रसीद के पाठ में)'),
    failed: t('Failed (receipt text)', 'असफल (रसीद के पाठ में)'),
    pending: t('Pending (receipt text)', 'लंबित (रसीद के पाठ में)'),
    conflicting: t('Conflicting status text', 'स्थिति के पाठ में विरोधाभास'),
    unknown,
  }
  const methods = { upi: 'UPI', card: t('Card', 'कार्ड'), bank_transfer: t('Bank transfer', 'बैंक ट्रांसफ़र'), unknown }
  const fields = [
    [t('Amount', 'राशि'), details.amount ? [details.currency, details.amount].filter(Boolean).join(' ') : unknown],
    [t('Payment method', 'भुगतान का तरीका'), methods[details.paymentMethod] || unknown],
    [t('Status shown', 'दिखाई गई स्थिति'), statuses[details.paymentStatus] || unknown],
    [t('Recipient', 'प्राप्तकर्ता'), details.recipient || unknown],
    [t('Provider', 'सेवा प्रदाता'), details.provider || unknown],
    [t('Date shown', 'दिखाई गई तारीख'), details.dateText || unknown],
    [t('Reference IDs', 'संदर्भ ID'), details.referenceIds.length ? details.referenceIds.join(', ') : unknown],
  ]
  const summary = analysis.summaryCode === 'warning_signs'
    ? t('Some text needs checking. Review the findings below.', 'कुछ पाठ की जाँच ज़रूरी है। नीचे दिए निष्कर्ष देखें।')
    : analysis.summaryCode === 'insufficient_text'
      ? t('There is not enough readable text to assess this receipt.', 'इस रसीद की जाँच के लिए पढ़ने योग्य पाठ पर्याप्त नहीं है।')
      : t('No obvious text warning signs were found. This does not confirm the receipt is genuine.', 'पाठ में स्पष्ट चेतावनी संकेत नहीं मिले। इससे रसीद का असली होना साबित नहीं होता।')

  return (
    <section className="ui-card min-w-0 p-5 sm:p-6" aria-labelledby="receipt-results-title" aria-live="polite">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h2 className="text-xl font-bold" id="receipt-results-title">{t('Receipt review', 'रसीद की समीक्षा')}</h2>
        <span className="status-badge">{t('Needs verification', 'सत्यापन ज़रूरी है')}</span>
      </div>
      <p className="notice notice-warning mt-4 text-sm">{summary}</p>
      <p className="text-muted mt-3 text-sm">{t('These details come from text recognition, not a bank or payment-provider confirmation. Screenshots can be edited.', 'यह जानकारी अक्षर पहचान से मिली है, बैंक या भुगतान प्रदाता की पुष्टि से नहीं। स्क्रीनशॉट बदले जा सकते हैं।')}</p>
      <dl className="mt-5 grid gap-4 sm:grid-cols-2">
        {fields.map(([label, value]) => (
          <div key={label} className="min-w-0">
            <dt className="text-muted text-xs">{label}</dt>
            <dd className="mt-1 break-words text-sm font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      {findings.length > 0 && (
        <div className="mt-6">
          <h3 className="font-bold">{t('Text checks', 'पाठ की जाँच')}</h3>
          <ul className="mt-3 space-y-3">
            {findings.map((finding) => (
              <li key={finding.code} className={finding.severity === 'warning' ? 'notice notice-warning text-sm' : 'rounded-xl border p-3 text-sm'} style={finding.severity === 'warning' ? undefined : { borderColor: 'var(--border)' }}>
                <p className="font-semibold">{t(finding.title, finding.titleHi)}</p>
                <p className="mt-1 leading-relaxed">{t(finding.description, finding.descriptionHi)}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="mt-6">
        <h3 className="font-bold">{t('Verify before trusting this receipt', 'रसीद पर भरोसा करने से पहले सत्यापित करें')}</h3>
        <ul className="mt-3 list-disc space-y-2 pl-5 text-sm">
          {checks.map((check) => <li key={check.code}>{t(check.label, check.labelHi)}</li>)}
        </ul>
      </div>
    </section>
  )
}
