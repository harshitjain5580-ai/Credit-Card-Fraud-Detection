export function normalizePaymentStatus(data) {
  const validProvider = data?.provider === 'mock' && data.mode === 'mock' || data?.provider === 'razorpay' && ['test', 'live'].includes(data.mode)
  const enabled = validProvider && data.enabled === true
  return {
    provider: data?.provider === 'mock' ? 'mock' : 'razorpay', enabled, mode: enabled ? data.mode : 'disabled',
    reason: typeof data?.reason === 'string' ? data.reason : null,
  }
}
