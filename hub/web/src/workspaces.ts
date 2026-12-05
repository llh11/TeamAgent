/** Types at the four complex workspaces' existing authenticated API boundary. */
export type Request = (path: string, body?: object) => Promise<unknown>

type JsonObject = Record<string, unknown>

export interface PaperSection extends JsonObject {
  id: number
  paper_id: number
  rev: number
  title: string
  content: string
  status: string
}

export interface DagNode extends JsonObject {
  id: number
  kind: 'agent' | 'human'
  title: string
}

export interface RunnerJob extends JsonObject {
  id: number
  state: string
  runner_id: string
  task_id: number | null
}

export interface ForgeRelease extends JsonObject {
  id: string
  version: string
  strategy_id: string
  applicability: string
}

function object(value: unknown, label: string): JsonObject {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    throw new Error(`无法读取${label}`)
  }
  return value as JsonObject
}

function response(value: unknown, label: string): JsonObject {
  const body = object(value, label)
  if (body.ok === false) throw new Error(String(body.error ?? `无法读取${label}`))
  return body
}

function array<T>(value: unknown, label: string, valid: (item: JsonObject) => boolean): T[] {
  if (!Array.isArray(value)) throw new Error(`无法读取${label}`)
  for (const item of value) {
    if (!valid(object(item, label))) throw new Error(`${label}字段无效`)
  }
  return value as T[]
}

function identifier(value: number): number {
  if (!Number.isSafeInteger(value) || value < 1) throw new Error('无效的工作项编号')
  return value
}

export async function paperSection(get: Request, id: number) {
  const body = response(await get(`/api/papers/sections/${identifier(id)}`), '论文章节')
  const section = object(body.section, '论文章节')
  if (section.id !== id || !Number.isSafeInteger(section.rev) || typeof section.content !== 'string') {
    throw new Error('论文章节修订字段无效')
  }
  return { ...body, section: section as PaperSection }
}

export function reviewSection(post: Request, id: number, revision: number, decision: string, comment: unknown) {
  if (!Number.isSafeInteger(revision) || revision < 0) throw new Error('无效的审核修订号')
  return post(`/api/papers/sections/${identifier(id)}/review`, {
    decision, rev: revision, comment: typeof comment === 'string' ? comment : '',
  })
}

export async function orchestration(get: Request) {
  const body = response(await get('/api/orchestration'), '编排图')
  const graph = object(body.orchestration ?? body, '编排图')
  const nodes = array<DagNode>(graph.nodes, '编排节点', node =>
    Number.isSafeInteger(node.id) && (node.kind === 'agent' || node.kind === 'human') &&
    typeof node.title === 'string')
  return { ...body, orchestration: { ...graph, nodes } }
}

export async function runnerJobs(get: Request) {
  const body = response(await get('/api/runners/jobs'), 'Runner 作业')
  const jobs = array<RunnerJob>(body.jobs, 'Runner 作业', job =>
    Number.isSafeInteger(job.id) && typeof job.state === 'string' && typeof job.runner_id === 'string')
  return { ...body, jobs }
}

export async function forgeReleases(get: Request) {
  const body = response(await get('/api/engine/releases'), 'Forge 试用版本')
  return array<ForgeRelease>(body.releases, 'Forge 试用版本', release =>
    typeof release.id === 'string' && typeof release.version === 'string' &&
    typeof release.strategy_id === 'string' && typeof release.applicability === 'string')
}

export const workspaces = { paperSection, reviewSection, orchestration, runnerJobs, forgeReleases }

declare global {
  interface Window {
    TeamAgentWorkspace?: typeof workspaces
  }
}

if (typeof window !== 'undefined') window.TeamAgentWorkspace = workspaces
