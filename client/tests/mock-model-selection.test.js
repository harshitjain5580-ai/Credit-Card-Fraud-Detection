import assert from 'node:assert/strict'
import test from 'node:test'
import mockApiAdapter from '../src/mocks/mockApi.js'

const row = { Time: 0, ...Object.fromEntries(Array.from({ length: 28 }, (_, index) => [`V${index + 1}`, 0])), Amount: 100 }
const headers = { Authorization: 'Bearer mock-token-model-selection%40example.com' }
const request = (method, url, data, params) => mockApiAdapter({ method, url, data, params, headers })
const score = (model) => request('post', '/api/predictions/batch', { transactions: [row, { ...row, V14: -5 }], ...(model === undefined ? {} : { model }) })

test('mock single-model selections preserve existing placeholder responses', async () => {
  const defaultResult = (await score()).data
  assert.deepEqual((await score('xgboost')).data, defaultResult)
  assert.deepEqual((await score('random_forest')).data, defaultResult)
  assert.deepEqual(defaultResult.items.map(item => item.isFlagged), [false, true])
  for (const item of defaultResult.items) {
    assert.equal(item.modelVersion, 'mock-v1-placeholder')
    assert.equal(item.threshold, 0.5)
    assert.equal(Object.hasOwn(item, 'modelBreakdown'), false)
    assert.equal(Object.hasOwn(item, 'modelsAgree'), false)
  }
})

test('mock ensemble matches component mean and flags without persisting predictions', async () => {
  const before = (await request('get', '/api/transactions')).data.total
  const result = (await score('ensemble')).data
  assert.equal(result.count, 2)
  for (const item of result.items) {
    assert.equal(item.modelVersion, 'mock-ensemble-v1-placeholder')
    assert.deepEqual(item.modelBreakdown.map(component => component.model), ['xgboost', 'random_forest'])
    for (const component of item.modelBreakdown) {
      assert.match(component.modelVersion, /^mock-.*placeholder$/)
      assert.equal(component.isFlagged, component.fraudProbability >= component.threshold)
    }
    assert.equal(item.fraudProbability, (item.modelBreakdown[0].fraudProbability + item.modelBreakdown[1].fraudProbability) / 2)
    assert.equal(item.isFlagged, item.fraudProbability >= item.threshold)
    assert.equal(item.modelsAgree, item.modelBreakdown[0].isFlagged === item.modelBreakdown[1].isFlagged)
  }
  assert.equal((await request('get', '/api/transactions')).data.total, before)
  assert.deepEqual((await score()).data, (await score('xgboost')).data)
})

test('mock model metadata respects selection and unsupported selections are rejected', async () => {
  const metadata = (await request('get', '/api/model-info', undefined, { model: 'ensemble' })).data
  const scored = (await score('ensemble')).data.items[0]
  assert.equal(metadata.model_version, scored.modelVersion)
  assert.equal(metadata.threshold, scored.threshold)
  const defaultMetadata = (await request('get', '/api/model-info')).data
  assert.deepEqual((await request('get', '/api/model-info?model=random_forest')).data, defaultMetadata)
  for (const model of ['unknown', '', null]) {
    await assert.rejects(score(model), error => error.response.status === 422)
  }
  await assert.rejects(request('get', '/api/model-info?model=unknown'), error => error.response.status === 422)
  await assert.rejects(mockApiAdapter({ method: 'post', url: '/api/predictions/batch', data: { transactions: [row], model: 'ensemble' } }), error => error.response.status === 401)
})
