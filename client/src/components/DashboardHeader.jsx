import { usePreferences } from '../context/PreferencesContext'

export default function DashboardHeader({
  userName,
  activeAction,
  paymentStatus,
  checkingPayments,
  onSimulate,
  onCheckout,
}) {
  const { t } = usePreferences()
  const isBusy = Boolean(activeAction)

  // The API decides which provider is available; a browser preference cannot enable payments.
  let checkoutLabel = t('Payments unavailable', 'भुगतान उपलब्ध नहीं')
  if (activeAction === 'checkout') {
    checkoutLabel = t('Starting checkout…', 'चेकआउट शुरू हो रहा है…')
  } else if (paymentStatus?.provider === 'mock' && paymentStatus?.enabled) {
    checkoutLabel = t('Try test payment', 'टेस्ट भुगतान आज़माएँ')
  } else if (paymentStatus?.mode === 'test') {
    checkoutLabel = t('Pay with Razorpay (test)', 'Razorpay से भुगतान (टेस्ट)')
  } else if (paymentStatus?.mode === 'live') {
    checkoutLabel = t('Pay with Razorpay (live)', 'Razorpay से भुगतान (असली)')
  }

  return (
    <section className="flex flex-col justify-between gap-5 2xl:flex-row 2xl:items-end">
      <div>
        <p className="text-muted mb-2 text-sm">
          {userName
            ? t('Welcome back, ', 'फिर से स्वागत है, ') + userName
            : t('Your payment risk console', 'आपका भुगतान जोखिम कंसोल')}
        </p>
        <h1 className="page-heading">{t('Transaction overview', 'लेन-देन का अवलोकन')}</h1>
        <p className="text-muted mt-2 max-w-2xl text-sm leading-6">
          {t('Monitor payment activity, review risk, and keep an eye on scoring health.', 'भुगतान गतिविधि, जोखिम और स्कोरिंग की स्थिति पर नज़र रखें।')}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <button
          className="ui-button"
          disabled={isBusy}
          onClick={() => onSimulate(10, 'random', 'simulate')}
          type="button"
        >
          {activeAction === 'simulate'
            ? t('Simulating…', 'सिमुलेट हो रहा है…')
            : t('Simulate 10 transactions', '10 लेन-देन सिमुलेट करें')}
        </button>
        <button
          className="ui-button ui-button-danger"
          disabled={isBusy}
          onClick={() => onSimulate(5, 'fraud', 'fraud')}
          type="button"
        >
          {activeAction === 'fraud'
            ? t('Creating burst…', 'नमूने बन रहे हैं…')
            : t('Simulate fraud burst', 'धोखाधड़ी के नमूने बनाएँ')}
        </button>
        <button
          className="ui-button ui-button-primary"
          disabled={isBusy || checkingPayments || !paymentStatus?.enabled}
          onClick={onCheckout}
          type="button"
        >
          {checkoutLabel}
        </button>
      </div>
    </section>
  )
}
