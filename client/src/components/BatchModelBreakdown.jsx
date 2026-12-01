import { usePreferences } from '../context/PreferencesContext'
import { formatProbability } from '../utils/transactionDisplay'

export default function BatchModelBreakdown({ item }) {
  const { t, locale } = usePreferences()
  const models = Array.isArray(item.modelBreakdown) ? item.modelBreakdown : []
  if (!models.length) return <span className="text-muted">—</span>

  return (
    <div className="space-y-2 text-xs">
      {models.map((model) => (
        <p key={model.model}>
          <strong>{model.model === 'random_forest' ? 'Random Forest' : 'XGBoost'}:</strong>{' '}
          {formatProbability(model.fraudProbability, locale)} · {model.isFlagged ? t('Flagged', 'चिह्नित') : t('Below threshold', 'सीमा से कम')}
          <span className="text-muted block">{t('Threshold', 'सीमा')}: {formatProbability(model.threshold, locale)}</span>
        </p>
      ))}
      <p className={item.modelsAgree === false ? 'font-semibold' : 'text-muted'}>
        {item.modelsAgree === true
          ? t('Both models agree on the flag', 'दोनों मॉडल चिह्नित करने पर सहमत हैं')
          : item.modelsAgree === false
            ? t('Models disagree — review carefully', 'मॉडलों में असहमति है — ध्यान से समीक्षा करें')
            : t('Agreement unavailable', 'सहमति की जानकारी नहीं है')}
      </p>
    </div>
  )
}
