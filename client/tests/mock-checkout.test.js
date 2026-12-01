import assert from 'node:assert/strict'
import test from 'node:test'
import { createCheckoutSessionStore, captureCheckoutLocation } from '../src/utils/checkoutSession.js'
import { normalizePaymentStatus } from '../src/utils/paymentStatus.js'
import { normalizeMockCheckoutResult } from '../src/utils/mockCheckout.js'
import { scoringReasonText, sourceText } from '../src/utils/transactionDisplay.js'

const origin = 'https://dashboard.example'
const url = origin + '/checkout?provider=mock&mode=mock&order_id=mock_order_abc123&amount=1234&currency=INR&session_token=private-mock-session'

test('mock provider must be explicitly enabled and cannot advertise real payment modes', () => {
  assert.deepEqual(normalizePaymentStatus({ provider: 'mock', mode: 'mock', enabled: true, reason: null }), { provider: 'mock', mode: 'mock', enabled: true, reason: null })
  for (const data of [{ provider: 'mock', mode: 'live', enabled: true }, { provider: 'mock', mode: 'test', enabled: true }, { provider: 'razorpay', mode: 'mock', enabled: true }, { provider: 'mock', mode: 'mock', enabled: false }, { provider: 'other', mode: 'mock', enabled: true }]) assert.equal(normalizePaymentStatus(data).enabled, false)
})

test('mock checkout refresh restores a provider-scoped session without its token in the URL', () => {
  const stored = new Map()
  const storage = { getItem: (key) => stored.get(key), setItem: (key, value) => stored.set(key, value), removeItem: (key) => stored.delete(key) }
  const sessions = createCheckoutSessionStore(() => storage)
  const clean = sessions.prepare(url, origin)
  assert.equal(clean, '/checkout?order_id=mock_order_abc123')
  const refreshed = createCheckoutSessionStore(() => storage).read('mock_order_abc123')
  assert.equal(refreshed.provider, 'mock')
  assert.equal(refreshed.mode, 'mock')
  assert.equal(refreshed.sessionToken, 'private-mock-session')
  assert.equal(refreshed.keyId, null)
  let replaced = ''
  captureCheckoutLocation({ location: { pathname: '/checkout', href: url }, history: { state: null, replaceState: (_state, _title, path) => { replaced = path } } }, sessions)
  assert.equal(replaced, clean)
  sessions.clear('mock_order_abc123')
  assert.equal(createCheckoutSessionStore(() => storage).read('mock_order_abc123'), null)
})

test('mock and Razorpay checkout details cannot be mixed or sent to another origin', () => {
  const sessions = createCheckoutSessionStore(() => null)
  for (const invalid of [url.replace('provider=mock', 'provider=razorpay'), url.replace('provider=mock', 'provider=other'), url.replace('mode=mock', 'mode=live'), url + '&key_id=rzp_live_key', url.replace('mock_order_', 'order_'), url.replace('currency=INR', 'currency=USD'), url.replace(origin, 'https://other.example')]) assert.throws(() => sessions.prepare(invalid, origin))
  const legacy = origin + '/checkout?order_id=order_old&key_id=rzp_test_key&mode=test&amount=100&currency=INR&session_token=old-token'
  assert.equal(sessions.prepare(legacy, origin), '/checkout?order_id=order_old')
  assert.equal(sessions.read('order_old').provider, 'razorpay')
})

test('success UI accepts only an explicitly unscored mock transaction', () => {
  const transaction = { id: 'mock-transaction', source: 'mock', paymentMode: 'mock', fraudProbability: null, riskLabel: 'UNSCORED', scoringReason: 'mock_payment', scoringStatus: 'pending_review', razorpayPaymentId: null, stripePaymentIntentId: null }
  assert.equal(normalizeMockCheckoutResult({ status: 'completed', transaction }).transaction.id, transaction.id)
  const reviewed = { ...transaction, reviewDecision: 'legit', isFlagged: false }
  assert.deepEqual(normalizeMockCheckoutResult({ status: 'completed', transaction: reviewed }).transaction, reviewed)
  for (const bad of [{ source: 'razorpay' }, { paymentMode: 'live' }, { fraudProbability: 0.9 }, { riskLabel: 'HIGH' }, { scoringReason: 'payment_model_untrained' }, { scoringStatus: 'scored' }, { razorpayPaymentId: 'pay_real' }, { stripePaymentIntentId: 'pi_real' }]) assert.throws(() => normalizeMockCheckoutResult({ status: 'completed', transaction: { ...transaction, ...bad } }))
  assert.throws(() => normalizeMockCheckoutResult({ status: 'completed', transaction: null }))
  assert.throws(() => normalizeMockCheckoutResult({ status: 'declined', transaction }))
  for (const status of ['declined', 'cancelled']) assert.deepEqual(normalizeMockCheckoutResult({ status, transaction: null }), { status, transaction: null })
  assert.equal(sourceText('mock', (en) => en, 'mock'), 'Test payment')
  assert.match(scoringReasonText({ scoringStatus: 'pending_review', scoringReason: 'mock_payment' }, (en) => en), /no money moved/)
})
