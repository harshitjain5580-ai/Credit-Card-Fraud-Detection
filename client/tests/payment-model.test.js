import assert from 'node:assert/strict'
import test from 'node:test'
import { hasPaymentScore, normalizePaymentModel, paymentModelStatusText } from '../src/utils/paymentModel.js'
import { scoringReasonText } from '../src/utils/transactionDisplay.js'

test('untrained models cannot display stale readiness or metrics', () => {
  const model = normalizePaymentModel({ status: 'untrained', ready: true, threshold: 0.5, metrics: { precision: 1 }, model_version: 'stale' })
  assert.equal(model.ready, false)
  assert.equal(model.metrics, null)
  assert.equal(model.model_version, null)
  assert.throws(() => normalizePaymentModel({ status: 'ready', ready: true }), /Incomplete/)
  assert.throws(() => normalizePaymentModel({ status: 'unknown' }), /Invalid/)
})

test('payment readiness requires a supported model and a valid threshold', () => {
  const valid = { status: 'ready', ready: true, threshold: 0.3, model_version: 'payment-v1', supported_currency: 'INR', supported_methods: ['card'] }
  assert.equal(normalizePaymentModel(valid).ready, true)
  for (const bad of [{ threshold: NaN }, { threshold: -1 }, { threshold: 1 }, { supported_methods: [] }, { supported_currency: 'USD' }, { ready: false }]) {
    assert.throws(() => normalizePaymentModel({ ...valid, ...bad }), /Incomplete/)
  }
})

test('payment confirmation never invents a score from null, strings or invalid probabilities', () => {
  for (const probability of [null, undefined, '0.9', -0.1, 1.1, NaN]) {
    assert.equal(hasPaymentScore({ scoringStatus: 'scored', fraudProbability: probability }), false)
  }
  assert.equal(hasPaymentScore({ scoringStatus: 'pending_review', fraudProbability: 0.9 }), false)
  assert.equal(hasPaymentScore({ scoringStatus: 'scored', fraudProbability: 0 }), true)
})

test('untrained payment AI is distinct from a model outage in both languages', () => {
  const pending = { scoringStatus: 'pending_review' }
  assert.match(scoringReasonText({ ...pending, scoringReason: 'payment_model_untrained' }, (en) => en), /untrained/)
  assert.match(scoringReasonText({ ...pending, scoringReason: 'payment_model_unavailable' }, (en) => en), /unavailable/)
  assert.match(scoringReasonText({ ...pending, scoringReason: 'payment_model_untrained' }, (_, hi) => hi), /प्रशिक्षित नहीं/)
  assert.equal(paymentModelStatusText('untrained', (en) => en), 'Untrained')
  assert.equal(normalizePaymentModel({ status: 'unsupported_features', ready: false }).ready, false)
  assert.equal(paymentModelStatusText('unsupported_features', (en) => en), 'Payment details not supported')
})
