import assert from 'node:assert/strict'
import test from 'node:test'
import { orchestration, paperSection, reviewSection, runnerJobs } from './workspaces'

test('paper reviews send the revision selected by the human reviewer', async () => {
  const posted: unknown[] = []
  await reviewSection(async (path, body) => posted.push(path, body), 4, 13, 'approve', '核对通过')
  assert.deepEqual(posted, ['/api/papers/sections/4/review', { decision: 'approve', rev: 13, comment: '核对通过' }])
  await assert.rejects(() => paperSection(async () => ({ section: { id: 9, rev: 1, content: '' } }), 4), /修订字段/)
})

test('the DAG and runner views reject malformed data', async () => {
  await assert.rejects(() => orchestration(async () => ({ nodes: [{ id: 3, kind: 'wrong', title: 'task' }] })), /编排节点/)
  await assert.rejects(() => runnerJobs(async () => ({ ok: false, error: '项目无权访问' })), /项目无权访问/)
})
