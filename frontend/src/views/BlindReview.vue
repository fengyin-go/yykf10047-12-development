<template>
  <section class="page blind-page" data-testid="blind-review">
    <header class="page-head">
      <div>
        <h2>盲审授权</h2>
        <p class="page-desc">
          结论稿在评审受理期间按领取凭证开放：只读脱敏附件，作者信息不出现在任何材料或下载结果里。
          稿件编号可以跨项目重复，读取一律按稿件条目加本人凭证定位。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="refresh-manuscripts" type="button" @click="refreshAll">
          刷新
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" data-testid="blind-error" role="alert">
      {{ errorMessage }}
    </p>
    <p v-if="noticeMessage" class="notice-text" data-testid="blind-notice" role="status">
      {{ noticeMessage }}
    </p>

    <form class="filter-bar" @submit.prevent="loadStatus">
      <label class="filter-item blind-credential-field">
        <span>本人领取凭证</span>
        <input
          v-model="credential"
          data-testid="credential-input"
          placeholder="粘贴本人获领的领取凭证"
        />
      </label>
      <button class="btn" data-testid="check-credential" type="submit">复查凭证状态</button>
      <button class="btn ghost" data-testid="clear-credential" type="button" @click="clearCredential">
        清除凭证
      </button>
    </form>

    <div v-if="credentialStatus" class="blind-status" data-testid="credential-status">
      <span :class="credentialStatus.valid ? 'pill ok' : 'pill revoked'">
        {{ credentialStatus.valid ? '凭证有效' : '凭证不可用' }}
      </span>
      <span data-testid="credential-status-text">{{ credentialStatus.说明 }}</span>
      <span class="blind-meta">
        持有人：{{ credentialStatus.评审员 ?? '—' }} · 稿件：
        {{ credentialStatus.稿件编号 ?? '—' }}（{{ credentialStatus.项目 ?? '—' }}）
        · 凭证版本：{{ credentialStatus.凭证版本 ?? '—' }} · 稿件当前版本：
        {{ credentialStatus.稿件当前版本 ?? '—' }}
      </span>
    </div>

    <h3 class="blind-section-title">盲审稿件</h3>
    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th>稿件编号</th>
          <th>项目</th>
          <th>版本</th>
          <th>结论编号</th>
          <th>当前轮次</th>
          <th>当前评审员</th>
          <th>按凭证读取</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in manuscripts"
          :key="String(row.id)"
          :data-testid="`manuscript-${row.id}`"
        >
          <td>{{ row.稿件编号 }}</td>
          <td>{{ row.项目 }}</td>
          <td>{{ row.版本 }}</td>
          <td>{{ row.结论编号 ?? '—' }}</td>
          <td>{{ row.当前轮次 || '未开始' }}</td>
          <td>{{ row.当前评审员 ?? '未派发' }}</td>
          <td class="row-actions">
            <button
              class="link"
              type="button"
              :data-testid="`read-material-${row.id}`"
              @click="openMaterial(row)"
            >
              打开脱敏附件
            </button>
            <button
              class="link"
              type="button"
              :data-testid="`download-attachment-${row.id}`"
              @click="download(row)"
            >
              下载附件
            </button>
            <button
              class="link"
              type="button"
              :data-testid="`assign-${row.id}`"
              @click="openAssign(row)"
            >
              派发
            </button>
          </td>
        </tr>
        <tr v-if="!manuscripts.length">
          <td colspan="7" class="empty-state">暂无可盲审稿件</td>
        </tr>
      </tbody>
    </table></div>

    <section v-if="material" class="blind-panel" data-testid="material-panel">
      <h3 class="blind-section-title">
        {{ material.稿件.稿件编号 }}（{{ material.稿件.项目 }} {{ material.稿件.版本 }}）
      </h3>
      <p class="blind-meta" data-testid="material-reader">
        读取人：{{ material.评审员 }} · 轮次：第 {{ material.轮次.轮次 }} 轮
      </p>
      <pre class="blind-material" data-testid="material-content">{{ material.稿件.附件内容 }}</pre>
      <div class="page-actions">
        <button
          class="btn primary"
          data-testid="open-old-session"
          type="button"
          @click="openReassign(material.稿件)"
        >
          在旧会话中改派
        </button>
      </div>

      <form class="blind-opinion" @submit.prevent="submit">
        <label class="create-field">
          <span>本轮评审意见</span>
          <textarea
            v-model="opinionText"
            data-testid="opinion-input"
            rows="4"
            placeholder="凭本人领取凭证提交；重投旧回执会返回原决定"
          ></textarea>
        </label>
        <div class="page-actions">
          <button class="btn primary" data-testid="submit-opinion" type="submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '提交评审意见' }}
          </button>
          <button class="btn ghost" type="button" data-testid="submit-old-receipt" @click="replayReceipt">
            用旧回执重投
          </button>
        </div>
      </form>
    </section>

    <section class="blind-panel" data-testid="receipt-panel">
      <h3 class="blind-section-title">意见回执</h3>
      <p class="blind-meta">
        回执只用于复查和重投，重投不会新建意见，也不会把旧意见算到新评审员名下。
      </p>
      <div v-for="(item, index) in receipts" :key="item.token" class="blind-receipt-row">
        <code class="blind-token" :data-testid="`receipt-${index}`">{{ item.token }}</code>
        <span>{{ item.label }}</span>
      </div>
      <p v-if="!receipts.length" class="blind-meta">还没有提交过意见。</p>
    </section>

    <section class="blind-panel" data-testid="conclusion-panel">
      <h3 class="blind-section-title">结论待审清单</h3>
      <form class="filter-bar" @submit.prevent="loadPending">
        <label class="filter-item">
          <span>结论 id</span>
          <input v-model="conclusionId" data-testid="conclusion-id" placeholder="如 1" />
        </label>
        <button class="btn" data-testid="load-pending" type="submit">读取待审清单</button>
      </form>
      <template v-if="pending">
        <p class="blind-meta" data-testid="pending-summary">
          {{ pending.说明 }} 待审 {{ pending.待审数量 }} 条。
        </p>
        <div class="blind-columns">
          <div>
            <h4>本轮待审</h4>
            <ul class="blind-list" data-testid="pending-list">
              <li v-for="item in pending.待审意见" :key="item.id">
                [第{{ item.轮次 }}轮] {{ item.评审员 }}：{{ item.内容 }}
              </li>
              <li v-if="!pending.待审意见.length" class="blind-meta">本轮暂无待审意见</li>
            </ul>
          </div>
          <div>
            <h4>历史意见（不可用于本轮审签）</h4>
            <ul class="blind-list" data-testid="history-list">
              <li v-for="item in pending.历史意见" :key="item.id">
                [第{{ item.轮次 }}轮] {{ item.评审员 }}：{{ item.内容 }}（{{ item.说明 }}）
              </li>
              <li v-if="!pending.历史意见.length" class="blind-meta">暂无历史意见</li>
            </ul>
          </div>
          <div>
            <h4>本轮已审签</h4>
            <ul class="blind-list" data-testid="signed-list">
              <li v-for="item in pending.已审签意见" :key="item.id">
                [第{{ item.轮次 }}轮] {{ item.评审员 }}：{{ item.内容 }}
              </li>
              <li v-if="!pending.已审签意见.length" class="blind-meta">暂无已审签意见</li>
            </ul>
          </div>
        </div>
        <div class="page-actions">
          <button
            class="btn primary"
            data-testid="consume-current"
            type="button"
            :disabled="!pending.待审意见.length"
            @click="consume(true)"
          >
            审签本轮受理意见
          </button>
          <button
            class="btn ghost"
            data-testid="consume-with-history"
            type="button"
            :disabled="!pending.历史意见.length"
            @click="consume(false)"
          >
            尝试带上历史意见审签
          </button>
        </div>
        <p v-if="pendingMessage" class="notice-text" data-testid="pending-message">{{ pendingMessage }}</p>
      </template>
    </section>

    <div v-if="assigning" class="modal-backdrop" data-testid="assign-modal">
      <form class="modal" @submit.prevent="confirmAssign">
        <h3>{{ assignMode === 'reassign' ? '在旧会话中改派' : '派发盲审' }}</h3>
        <p class="blind-meta">
          {{ assignTarget?.稿件编号 }}（{{ assignTarget?.项目 }} {{ assignTarget?.版本 }}）
        </p>
        <label class="create-field">
          <span>新评审员</span>
          <input v-model="assignReviewer" data-testid="assign-reviewer" required />
        </label>
        <label v-if="assignMode === 'reassign'" class="create-field">
          <span>本人当前领取凭证（原评审员）</span>
          <input v-model="assignCredential" data-testid="assign-credential" required />
        </label>
        <label v-if="assignMode === 'reassign'" class="create-field">
          <span>替换件内容（可选，留空则自动生成）</span>
          <textarea v-model="assignAttachment" data-testid="assign-attachment" rows="3"></textarea>
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="assigning = false">取消</button>
          <button class="btn primary" data-testid="confirm-assign" type="submit" :disabled="working">
            {{ working ? '处理中…' : '确认' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="receiptModal" class="modal-backdrop" data-testid="receipt-modal">
      <div class="modal">
        <h3>意见回执</h3>
        <p class="blind-meta">
          {{ receiptModal.message }}
          <span v-if="receiptModal.重复提交">（重复提交，返回原决定）</span>
        </p>
        <code class="blind-token" data-testid="new-receipt">{{ receiptModal.回执 }}</code>
        <div class="page-actions">
          <button class="btn primary" type="button" data-testid="close-receipt" @click="receiptModal = null">
            知道了
          </button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ manuscripts.length }} 份盲审稿件</span>
      <span class="blind-meta">作者信息已脱敏：材料与下载结果均不返回作者字段</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  assignManuscript,
  conclusionPending,
  consumeOpinions,
  credentialStatus as fetchCredentialStatus,
  downloadAttachment,
  listManuscripts,
  readMaterial,
  reassignManuscript,
  submitOpinion,
  type BlindCredentialStatus,
  type BlindManuscript,
  type ConclusionPending,
} from '@/api/blind-review'

const STORAGE_KEY = 'blind-review-credentials'

type ReceiptEntry = { token: string; label: string; manuscriptId: number }

const manuscripts = ref<BlindManuscript[]>([])
const credential = ref('')
const credentialStatus = ref<BlindCredentialStatus | null>(null)
const material = ref<{
  评审员: string
  稿件: BlindManuscript
  轮次: { id: number; 轮次: number; 状态: string }
} | null>(null)
const opinionText = ref('')
const submitting = ref(false)
const receipts = ref<ReceiptEntry[]>([])
const receiptModal = ref<{ message: string; 回执: string; 重复提交: boolean } | null>(null)
const conclusionId = ref('1')
const pending = ref<ConclusionPending | null>(null)
const pendingMessage = ref('')
const errorMessage = ref('')
const noticeMessage = ref('')
const assigning = ref(false)
const assignMode = ref<'assign' | 'reassign'>('assign')
const assignTarget = ref<BlindManuscript | null>(null)
const assignReviewer = ref('')
const assignCredential = ref('')
const assignAttachment = ref('')
const working = ref(false)

function resetMessages() {
  errorMessage.value = ''
  noticeMessage.value = ''
}

function loadReceipts() {
  try {
    receipts.value = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '[]') as ReceiptEntry[]
  } catch {
    receipts.value = []
  }
}

function saveReceipts() {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(receipts.value))
}

function clearCredential() {
  credential.value = ''
  credentialStatus.value = null
  material.value = null
  resetMessages()
}

async function refreshAll() {
  resetMessages()
  try {
    const payload = await listManuscripts()
    manuscripts.value = payload.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '盲审稿件读取失败'
  }
  if (credential.value) await loadStatus()
}

async function loadStatus() {
  if (!credential.value.trim()) {
    errorMessage.value = '请先填入本人获领的领取凭证'
    credentialStatus.value = null
    return
  }
  resetMessages()
  try {
    credentialStatus.value = await fetchCredentialStatus(credential.value.trim())
  } catch (error) {
    credentialStatus.value = null
    errorMessage.value = error instanceof Error ? error.message : '凭证状态读取失败'
  }
}

async function openMaterial(row: BlindManuscript) {
  resetMessages()
  if (!credential.value.trim()) {
    errorMessage.value = '缺少本人领取凭证，无法读取脱敏附件'
    return
  }
  try {
    material.value = await readMaterial(row.id, credential.value.trim())
  } catch (error) {
    material.value = null
    errorMessage.value = error instanceof Error ? error.message : '无权读取该稿件材料'
    await loadStatus()
  }
}

async function download(row: BlindManuscript) {
  resetMessages()
  try {
    await downloadAttachment(row.id, credential.value.trim())
    noticeMessage.value = `已下载 ${row.稿件编号}（${row.项目} ${row.版本}）的脱敏附件`
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '无权下载该稿件附件'
  }
}

function openAssign(row: BlindManuscript) {
  assignMode.value = 'assign'
  assignTarget.value = row
  assignReviewer.value = ''
  assignCredential.value = ''
  assignAttachment.value = ''
  assigning.value = true
}

function openReassign(row: BlindManuscript) {
  assignMode.value = 'reassign'
  assignTarget.value = row
  assignReviewer.value = ''
  assignCredential.value = credential.value.trim()
  assignAttachment.value = ''
  assigning.value = true
}

async function confirmAssign() {
  if (!assignTarget.value) return
  working.value = true
  resetMessages()
  try {
    const target = assignTarget.value
    if (assignMode.value === 'reassign') {
      const result = await reassignManuscript(
        target.id,
        assignReviewer.value.trim(),
        assignCredential.value.trim(),
        assignAttachment.value || undefined,
      )
      noticeMessage.value = result.message
      material.value = null
      await loadStatus()
    } else {
      const result = await assignManuscript(target.id, assignReviewer.value.trim())
      noticeMessage.value = `${result.message}（新凭证已签发，请线下交予 ${result.评审员}）`
    }
    assigning.value = false
    await refreshAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '派发失败'
  } finally {
    working.value = false
  }
}

async function submit() {
  if (!material.value) return
  submitting.value = true
  resetMessages()
  try {
    const result = await submitOpinion(
      material.value.稿件.id,
      opinionText.value,
      credential.value.trim(),
    )
    receipts.value = [
      ...receipts.value,
      {
        token: result.回执,
        label: `${material.value.稿件.稿件编号}（${material.value.稿件.项目} 第${result.entry.轮次}轮）`,
        manuscriptId: material.value.稿件.id,
      },
    ]
    saveReceipts()
    receiptModal.value = { message: result.message, 回执: result.回执, 重复提交: result.重复提交 }
    opinionText.value = ''
    await loadPending()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '意见提交失败'
  } finally {
    submitting.value = false
  }
}

async function replayReceipt() {
  if (!material.value) return
  const last = [...receipts.value].reverse().find((item) => item.manuscriptId === material.value?.稿件.id)
  if (!last) {
    errorMessage.value = '没有可用于重投的旧回执'
    return
  }
  submitting.value = true
  resetMessages()
  try {
    const result = await submitOpinion(
      material.value.稿件.id,
      opinionText.value,
      credential.value.trim(),
      last.token,
    )
    receiptModal.value = { message: result.message, 回执: result.回执, 重复提交: result.重复提交 }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '回执重投失败'
  } finally {
    submitting.value = false
  }
}

async function loadPending() {
  pendingMessage.value = ''
  const id = Number(conclusionId.value)
  if (!Number.isInteger(id) || id <= 0) {
    pending.value = null
    errorMessage.value = '请填写有效的结论 id'
    return
  }
  try {
    pending.value = await conclusionPending(id)
  } catch (error) {
    pending.value = null
    errorMessage.value = error instanceof Error ? error.message : '结论待审清单读取失败'
  }
}

async function consume(currentOnly: boolean) {
  if (!pending.value) return
  const ids = currentOnly
    ? pending.value.待审意见.map((item) => item.id)
    : [...pending.value.待审意见.map((item) => item.id), ...pending.value.历史意见.map((item) => item.id)]
  try {
    const result = await consumeOpinions(pending.value.conclusion_id, ids)
    pendingMessage.value = result.message
    await loadPending()
  } catch (error) {
    pendingMessage.value = error instanceof Error ? error.message : '意见审签失败'
  }
}

onMounted(async () => {
  loadReceipts()
  await refreshAll()
})
</script>
