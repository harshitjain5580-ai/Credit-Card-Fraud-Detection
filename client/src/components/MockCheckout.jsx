import { useState } from 'react'
import { Link } from 'react-router-dom'
import apiClient, { getApiErrorMessage, isMockMode } from '../api/client'
import { useAuth } from '../context/AuthContext'
import { usePreferences } from '../context/PreferencesContext'
import useRequestScope from '../hooks/useRequestScope'
import { checkoutSessions } from '../utils/checkoutSession'
import { normalizeMockCheckoutResult } from '../utils/mockCheckout'
import { formatAmount } from '../utils/transactionDisplay'
import Icon from './Icon'
import QuickPreferences from './QuickPreferences'

export default function MockCheckout({ session, orderId }) {
  const { t, locale, language } = usePreferences()
  const { user, loading } = useAuth()
  const requests = useRequestScope()
  const [activeOutcome, setActiveOutcome] = useState('')
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)

  async function complete(outcome) {
    if (!session || !user || result || requests.isPending()) return
    const request = requests.begin()
    if (!request) return
    setActiveOutcome(outcome)
    setError(null)
    try {
      const { data } = await apiClient.post('/api/payments/mock/complete', { sessionToken: session.sessionToken, outcome }, { signal: request.signal })
      const next = normalizeMockCheckoutResult(data)
      if (!request.isCurrent()) return
      setResult(next)
      checkoutSessions.clear(orderId)
    } catch (failure) {
      if (request.isCurrent()) setError(failure)
    } finally {
      if (request.isCurrent()) setActiveOutcome('')
      request.finish()
    }
  }

  const titles = {
    completed: t('Test payment completed', 'टेस्ट भुगतान पूरा हुआ'),
    declined: t('Test payment declined', 'टेस्ट भुगतान अस्वीकार हुआ'),
    cancelled: t('Test payment cancelled', 'टेस्ट भुगतान रद्द हुआ'),
  }
  return <main className="auth-page">
    <div className="auth-toolbar flex flex-wrap items-center justify-between gap-4">
      <Link className="flex items-center gap-3 font-bold" to="/"><Icon name="shield" size={28} />{t('Fraud Detection', 'धोखाधड़ी की पहचान')}</Link>
      <QuickPreferences />
    </div>
    <section className="ui-card checkout-card mx-auto w-full max-w-xl p-6 sm:p-9" aria-busy={Boolean(activeOutcome)}>
      <div className="notice notice-warning mb-6 text-sm" role="note"><strong>{t('Test payment — no real money', 'टेस्ट भुगतान — असली पैसे नहीं')}</strong><p className="mt-1">{t('No money is charged. Do not enter card, UPI or bank details.', 'पैसे नहीं कटते। कार्ड, UPI या बैंक की जानकारी न दें।')}</p></div>
      <p className="eyebrow">{t('Payment simulator', 'भुगतान सिमुलेटर')}</p>
      <h1 className="mt-2 text-3xl font-bold">{result ? titles[result.status] : t('Try a test payment', 'टेस्ट भुगतान आज़माएँ')}</h1>
      {session && <div className="checkout-total my-6 rounded-2xl border p-5" style={{ borderColor: 'var(--border)' }}><p className="text-muted text-sm">{t('Test amount', 'टेस्ट राशि')}</p><p className="mt-1 text-3xl font-bold">{formatAmount(session.amount / 100, session.currency, locale)}</p></div>}
      {result ? <div className="space-y-4" role="status" aria-live="polite">
        <p className="text-muted text-sm leading-relaxed">{result.status === 'completed'
          ? t('One test transaction was saved without an AI score. No money was charged.', 'एक टेस्ट लेन-देन बिना AI स्कोर के सहेजा गया। पैसे नहीं कटे।')
          : t('No transaction was added and no money was moved. Start a new checkout to try another outcome.', 'कोई लेन-देन नहीं जोड़ा गया और पैसे नहीं कटे। दूसरा परिणाम आज़माने के लिए नया चेकआउट शुरू करें।')}</p>
        {result.status === 'completed' && <p className="text-sm">{result.transaction.reviewDecision ? t('The existing manual review decision has been preserved.', 'पहले की मैन्युअल समीक्षा का निर्णय सुरक्षित है।') : t('This test transaction is flagged for manual review.', 'यह टेस्ट लेन-देन मैन्युअल समीक्षा के लिए चिह्नित है।')}</p>}
        {result.status === 'completed' && <Link className="ui-button w-full" to="/flagged">{t('Review test transaction', 'टेस्ट लेन-देन की समीक्षा करें')}</Link>}
        <Link className="ui-button ui-button-primary w-full" to="/">{t('Return to dashboard', 'डैशबोर्ड पर वापस जाएँ')}</Link>
      </div> : <>
        {loading ? <p role="status" className="text-muted text-sm">{t('Checking your session…', 'आपके सत्र की जाँच हो रही है…')}</p>
          : !session ? <p role="alert" className="notice notice-error text-sm">{t('This test payment link is incomplete or expired. Start again from the dashboard.', 'टेस्ट भुगतान लिंक अधूरा है या उसकी अवधि समाप्त हो गई है। डैशबोर्ड से फिर शुरू करें।')}</p>
            : !user ? <p role="alert" className="notice notice-warning text-sm">{t('Sign in to the account that started this checkout, then return here.', 'जिस खाते से यह चेकआउट शुरू किया था उसमें साइन इन करें, फिर यहाँ वापस आएँ।')} <Link className="underline" to="/login">{t('Sign in', 'साइन इन करें')}</Link></p>
              : <div className="space-y-3">
                <p className="text-muted mb-4 text-sm">{t('Choose an outcome to test. Only a successful test adds a transaction.', 'जाँचने के लिए परिणाम चुनें। केवल सफल टेस्ट से लेन-देन जुड़ता है।')}</p>
                <button type="button" className="ui-button ui-button-primary w-full" disabled={Boolean(activeOutcome)} onClick={() => complete('success')}>{activeOutcome === 'success' ? t('Saving…', 'सहेजा जा रहा है…') : t('Test successful payment', 'सफल भुगतान की जाँच करें')}</button>
                <div className="grid gap-3 sm:grid-cols-2">
                  <button type="button" className="ui-button w-full" disabled={Boolean(activeOutcome)} onClick={() => complete('declined')}>{t('Test decline', 'अस्वीकृति की जाँच करें')}</button>
                  <button type="button" className="ui-button w-full" disabled={Boolean(activeOutcome)} onClick={() => complete('cancelled')}>{t('Cancel test payment', 'टेस्ट भुगतान रद्द करें')}</button>
                </div>
              </div>}
        {error && <p role="alert" className="notice notice-error mt-4 text-sm">{getApiErrorMessage(error, t('The test payment could not finish. Retry the same outcome or return to the dashboard.', 'टेस्ट भुगतान पूरा नहीं हुआ। वही परिणाम फिर आज़माएँ या डैशबोर्ड पर वापस जाएँ।'), language)}</p>}
        <Link className="text-muted mt-5 block text-center text-sm underline underline-offset-4" to="/">{t('Return without completing', 'पूरा किए बिना वापस जाएँ')}</Link>
      </>}
      {isMockMode && <p className="text-muted mt-6 text-xs">{t('Browser mock mode: these example records reset when the page reloads.', 'ब्राउज़र के नमूना मोड में पेज दोबारा लोड करने पर ये रिकॉर्ड रीसेट होते हैं।')}</p>}
    </section>
  </main>
}
