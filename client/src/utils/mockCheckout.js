export function normalizeMockCheckoutResult(data) {
  if (!data || !['completed', 'declined', 'cancelled'].includes(data.status)) throw new Error('Invalid mock checkout response.')
  const item = data.transaction
  if (data.status === 'completed') {
    if (!item || typeof item.id !== 'string' || !item.id || item.source !== 'mock' || item.paymentMode !== 'mock' ||
        item.fraudProbability !== null || item.riskLabel !== 'UNSCORED' || item.scoringReason !== 'mock_payment' ||
        item.scoringStatus !== 'pending_review' || item.razorpayPaymentId !== null || item.stripePaymentIntentId !== null) {
      throw new Error('The service did not confirm a simulated transaction.')
    }
  } else if (item !== null) throw new Error('An unsuccessful mock checkout must not create a transaction.')
  return { status: data.status, transaction: item }
}
