<template>
  <el-dialog v-model="visible" append-to-body :close-on-click-modal="false" width="min(720px, 94vw)"
    top="5vh" :title="t(preview ? 'ecn.mail.preview' : 'ecn.mail.draft')" @closed="emit('close')">
    <div class="mail-content">
      <article v-if="preview" class="mail-preview">
        <h3>{{ draft.subject }}</h3>
        <p>{{ t('ecn.mail.to') }}　{{ recipients.join(', ') }}</p>
        <p v-if="copies.length">{{ t('ecn.mail.cc') }}　{{ copies.join(', ') }}</p>
        <div class="mail-body">{{ draft.body }}</div>
        <p v-if="draft.link" class="mail-link">
          {{ t('ecn.mail.link') }}　<a :href="draft.link" target="_blank" rel="noopener noreferrer">{{ draft.link }}</a>
        </p>
      </article>
      <el-form v-else label-position="top" @submit.prevent>
        <el-form-item :label="t('ecn.mail.to')">
          <el-input v-model="draft.to" :placeholder="t('ecn.mail.addresses')" />
        </el-form-item>
        <el-form-item :label="t('ecn.mail.cc')">
          <el-input v-model="draft.cc" :placeholder="t('ecn.mail.addresses')" />
        </el-form-item>
        <el-form-item :label="t('ecn.mail.subject')">
          <el-input v-model="draft.subject" />
        </el-form-item>
        <el-form-item :label="t('ecn.mail.link')">
          <el-input v-model.trim="draft.link" :placeholder="t('ecn.mail.missingLink')" clearable />
        </el-form-item>
        <el-form-item :label="t('ecn.mail.body')">
          <el-input v-model="draft.body" type="textarea" :autosize="{ minRows: 7, maxRows: 12 }" />
        </el-form-item>
        <div v-if="validationError" role="alert" class="mail-error">{{ validationError }}</div>
      </el-form>
    </div>
    <template #footer>
      <div class="mail-footer">
        <span>{{ t('ecn.mail.confirm') }}</span>
        <el-button v-if="!preview" @click="visible = false">{{ t('common.actions.cancel') }}</el-button>
        <el-button v-if="!preview" type="primary" :disabled="!!validationError" @click="preview = true">
          {{ t('ecn.mail.preview') }}
        </el-button>
        <el-button v-if="preview" @click="preview = false">{{ t('ecn.mail.edit') }}</el-button>
        <a v-if="preview" class="gmail-compose" :href="composeUrl" target="_blank" rel="noopener noreferrer">
          {{ t('ecn.mail.open') }}
        </a>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import type { EcnRecord } from '@/scripts/types'

const props = defineProps<{ record: EcnRecord }>()
const emit = defineEmits<{ close: [] }>()
const { t } = useI18n()
const visible = ref(true)
const preview = ref(false)
const record = props.record
const number = record.ecn_number || record.form_number || 'ECN'
const title = record.ecn_title && record.ecn_title !== number ? record.ecn_title : record.change_item || record.product_name
const fields = [
  ['ecn.ipqc.columns.number', number],
  ['ecn.edit.fields.ecn_title', record.ecn_title !== number ? record.ecn_title : ''],
  ['ecn.table.product', record.product_name],
  ['ecn.table.changeItem', record.change_item],
  ['ecn.ipqc.columns.purpose', record.extra_fields?.purpose],
  ['ecn.ipqc.columns.before', record.before_change],
  ['ecn.ipqc.columns.after', record.after_change],
  ['ecn.table.changeDate', record.change_date],
  ['ecn.table.changedBy', record.changed_by || record.extra_fields?.issuer],
]
function field(label: string, value: string): string {
  return t('ecn.mail.field', { label: t(label), value })
}

function validLink(link: string): boolean {
  try {
    return ['https:', 'http:'].includes(new URL(link).protocol)
  } catch {
    return false
  }
}

const draft = reactive({
  to: 'andy.hu@opentrons.com',
  cc: '',
  subject: ('[' + number + '] ' + (title || '')).replace(/[\r\n]+/g, ' ').trim(),
  link: validLink(record.record_url) ? record.record_url : '',
  body: [t('ecn.mail.intro'), '', ...fields.filter(([, value]) => value?.trim()).map(([label, value]) => field(label, value))].join('\n'),
})

function addresses(text: string): string[] {
  return [...new Set(text.split(/[,;，；]/).map(address => address.trim()).filter(Boolean))]
}

const recipients = computed(() => addresses(draft.to))
const copies = computed(() => addresses(draft.cc).filter(address => !recipients.value.includes(address)))
const validationError = computed(() => {
  if (!recipients.value.length || !draft.subject.trim() || !draft.body.trim()) return t('ecn.mail.required')
  if ([...recipients.value, ...copies.value].some(address => !/^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(address))) {
    return t('ecn.mail.invalidAddress')
  }
  if (draft.link && !validLink(draft.link)) return t('ecn.mail.invalidLink')
  return ''
})
const composeUrl = computed(() => {
  const body = draft.link ? [draft.body, field('ecn.mail.link', draft.link)].join('\n\n') : draft.body
  const params = new URLSearchParams({ view: 'cm', fs: '1', to: recipients.value.join(','), su: draft.subject, body })
  if (copies.value.length) params.set('cc', copies.value.join(','))
  return 'https://mail.google.com/mail/?' + params.toString()
})
</script>

<style scoped>
.mail-content { max-height: 65vh; overflow: auto; padding: 0 6px; }
.mail-content :deep(.el-form-item) { margin-bottom: 12px; }
.mail-content :deep(.el-form-item__label) { margin-bottom: 4px; font-weight: 600; }
.mail-preview { padding: 20px; border: 1px solid #dce5eb; border-radius: 10px; overflow-wrap: anywhere; }
.mail-preview h3 { margin: 0 0 16px; font-size: 18px; color: #183346; }
.mail-preview p { margin: 6px 0; line-height: 1.6; }
.mail-body { border-top: 1px solid #dce5eb; padding-top: 16px; margin: 18px 0; white-space: pre-wrap; line-height: 1.7; color: #253c4d; }
.mail-link a { color: #087866; }
.mail-error { color: #ac321c; }
.mail-footer { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 10px; }
.mail-footer span { margin-right: auto; color: #526477; font-size: 13px; text-align: left; }
.mail-footer .el-button { margin: 0; }
.gmail-compose { padding: 8px 16px; color: white; background: #087866; border-radius: 5px; text-decoration: none; }
.gmail-compose:hover { background: #056152; }
</style>
