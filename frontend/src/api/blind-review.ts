/** 盲审授权接口：领取凭证一律放在 X-Blind-Credential 头里往返。 */
import { request } from './client'

const CREDENTIAL_HEADER = 'X-Blind-Credential'

export type BlindManuscript = {
  id: number
  manuscript_id?: number
  稿件编号: string
  项目: string
  版本: string
  结论编号?: string
  结论摘要?: string
  状态?: string
  当前评审员?: string | null
  当前轮次?: number
  评审员已领取凭证?: boolean
  轮次数量?: number
  有附件?: boolean
  [key: string]: unknown
}

export type BlindCredentialStatus = {
  valid: boolean
  已收回: boolean
  收回时间: string | null
  收回原因: string | null
  评审员: string | null
  轮次: number | null
  稿件编号: string | null
  项目: string | null
  凭证版本: string | null
  稿件当前版本: string | null
  轮次状态: string | null
  说明: string
}

export type BlindOpinion = {
  id: number
  稿件编号: string
  项目: string
  轮次: number
  评审员: string
  版本: string
  内容: string
  提交时间: string
  状态: string
  结论编号?: string
  可审签: boolean
  说明?: string
}

export type ConclusionPending = {
  conclusion_id: number
  conclusion: { id: number; 结论编号: string; 关联方案: string; 负责人: string; status: string } | null
  manuscripts: BlindManuscript[]
  本轮: { id: number; 轮次: number; 评审员: string; 状态: string } | null
  待审意见: BlindOpinion[]
  已审签意见: BlindOpinion[]
  历史意见: BlindOpinion[]
  待审数量: number
  说明: string
}

async function readJson<T>(response: Response, fallback: string): Promise<T> {
  if (!response.ok) {
    let message = fallback
    try {
      const body = (await response.json()) as { detail?: { message?: string } | string }
      message =
        typeof body.detail === 'string' ? body.detail : body.detail?.message ?? fallback
    } catch {
      /* 后端返回非 JSON 时沿用默认文案 */
    }
    throw new Error(message)
  }
  return (await response.json()) as T
}

function withCredential(credential?: string): HeadersInit {
  return credential ? { [CREDENTIAL_HEADER]: credential } : {}
}

export async function listManuscripts(): Promise<{ items: BlindManuscript[]; total: number }> {
  return readJson(await request('/api/review/blind/manuscripts'), '盲审稿件读取失败')
}

export async function readMaterial(
  manuscriptId: number,
  credential: string,
): Promise<{ 评审员: string; 稿件: BlindManuscript; 轮次: { id: number; 轮次: number; 状态: string } }> {
  return readJson(
    await request(`/api/review/blind/manuscripts/${manuscriptId}/material`, {
      headers: withCredential(credential),
    }),
    '无权读取该稿件材料',
  )
}

export async function downloadAttachment(
  manuscriptId: number,
  credential: string,
): Promise<void> {
  const response = await request(`/api/review/blind/manuscripts/${manuscriptId}/attachment`, {
    headers: withCredential(credential),
  })
  if (!response.ok) throw new Error('无权下载该稿件附件')
  const disposition = response.headers.get('Content-Disposition') ?? ''
  const encoded = /filename\*=UTF-8''([^;]+)/.exec(disposition)?.[1]
  const filename = encoded ? decodeURIComponent(encoded) : `R6-${manuscriptId}.txt`
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function credentialStatus(credential: string): Promise<BlindCredentialStatus> {
  return readJson(
    await request('/api/review/blind/credentials/status', {
      headers: withCredential(credential),
    }),
    '凭证状态读取失败',
  )
}

export async function listCredentials(): Promise<{
  items: Array<{
    id: number
    轮次: number
    评审员: string
    稿件编号: string
    项目: string
    版本: string
    收回时间: string | null
    收回原因: string | null
    已收回: boolean
  }>
}> {
  return readJson(await request('/api/review/blind/credentials'), '凭证列表读取失败')
}

export async function assignManuscript(
  manuscriptId: number,
  reviewer: string,
): Promise<{ ok: boolean; message: string; credential: string; 评审员: string }> {
  return readJson(
    await request(`/api/review/blind/manuscripts/${manuscriptId}/assign`, {
      method: 'POST',
      body: JSON.stringify({ reviewer }),
    }),
    '派发失败',
  )
}

export async function reassignManuscript(
  manuscriptId: number,
  reviewer: string,
  actingCredential: string,
  newAttachment?: string,
): Promise<{
  ok: boolean
  message: string
  credential: string
  旧版本: string
  新版本: string
}> {
  return readJson(
    await request(`/api/review/blind/manuscripts/${manuscriptId}/reassign`, {
      method: 'POST',
      body: JSON.stringify({
        reviewer,
        acting_credential: actingCredential,
        new_attachment: newAttachment,
      }),
    }),
    '改派失败',
  )
}

export async function submitOpinion(
  manuscriptId: number,
  content: string,
  credential: string,
  receipt?: string,
): Promise<{ ok: boolean; message: string; 回执: string; 重复提交: boolean; entry: BlindOpinion }> {
  return readJson(
    await request(`/api/review/blind/manuscripts/${manuscriptId}/opinions`, {
      method: 'POST',
      headers: { ...withCredential(credential), 'Content-Type': 'application/json' },
      body: JSON.stringify({ content, receipt }),
    }),
    '意见提交失败',
  )
}

export async function conclusionPending(conclusionId: number): Promise<ConclusionPending> {
  return readJson(
    await request(`/api/review/blind/conclusions/${conclusionId}/pending`),
    '结论待审清单读取失败',
  )
}

export async function consumeOpinions(
  conclusionId: number,
  opinionIds: number[],
): Promise<{ ok: boolean; message: string }> {
  return readJson(
    await request(`/api/review/blind/conclusions/${conclusionId}/consume`, {
      method: 'POST',
      body: JSON.stringify({ opinion_ids: opinionIds }),
    }),
    '意见审签失败',
  )
}
