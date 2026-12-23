<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { useStudio } from '../../services/studio'
import { request, uploadVoice } from '../../services/api'
import contract from '../../services/voice-agreement.json'
const s = useStudio(),
  accepted = ref(false),
  granted = ref(false),
  recording = ref(false),
  file = ref(''),
  name = ref(''),
  words = ref(''),
  expanded = ref(false)
const progress = ref('')
let timer: ReturnType<typeof setTimeout> | undefined
let disposed = false
let mic: UniApp.RecorderManager | undefined
onMounted(() =>
  s.run(async () => {
    granted.value = (await request('/api/voice-consent')).granted
  }),
)
onUnmounted(() => {
  disposed = true
  clearTimeout(timer)
  if (recording.value) mic?.stop()
})
function record() {
  // #ifdef APP-PLUS
  if (!mic) {
    mic = uni.getRecorderManager()
    mic.onStop((r) => {
      file.value = r.tempFilePath
      recording.value = false
    })
    mic.onError(() => {
      recording.value = false
      s.warn('请检查麦克风权限')
    })
  }
  if (recording.value) {
    mic.stop()
    return
  }
  recording.value = true
  file.value = ''
  mic.start({ duration: 30000, format: 'mp3', numberOfChannels: 1, sampleRate: 16000 })
  // #endif
  // #ifdef H5
  s.warn('录音请在 App 内操作')
  // #endif
}
async function grant() {
  if (!accepted.value) throw Error('请先阅读并同意声纹授权协议')
  granted.value = (
    await request('/api/voice-consent', { accepted: true, version: contract.version })
  ).granted
}
function revoke() {
  uni.showModal({
    title: '确认撤回授权？',
    content: '将停用个人声音克隆，并提交录音与声纹删除申请。',
    success: (r) => {
      if (r.confirm)
        s.run(async () => {
          await request('/api/voice-consent', undefined, 'DELETE')
          granted.value = false
          accepted.value = false
          file.value = ''
        })
    },
  })
}
async function upload() {
  if (!name.value.trim() || words.value.trim().length < 5 || !file.value)
    throw Error('请完成录音，填写名称和至少五个字的原文')
  const job = await uploadVoice(file.value, {
    name: name.value,
    ref_text: words.value,
    consent_version: contract.version,
  })
  file.value = ''
  progress.value = '已排队，等待处理'
  await track(job.id)
}
async function track(id: string) {
  if (disposed) return
  try {
    const r = await request('/api/jobs/' + id)
    if (disposed) return
    if (r.status === 'done') {
      progress.value = '音色已创建'
      await s.refresh()
      return
    }
    if (['failed', 'cancelled'].includes(r.status)) {
      progress.value = r.error || '任务未完成'
      return
    }
    progress.value = r.status === 'queued' ? '等待处理' : '正在克隆音色'
    timer = setTimeout(() => track(id), 2500)
  } catch {
    progress.value = '无法读取进度，请稍后刷新声音列表'
  }
}
</script>
<template>
  <view class="sheet"
    ><view class="bold">录制专属音色</view
    ><view class="sub"
      >仅录制你有权使用的声音，建议 10–20 秒。{{
        s.lab ? '本地联调不采集录音、不执行真实克隆。' : ''
      }}</view
    ><view class="line accent" @click="expanded = !expanded"
      >{{ contract.title }}　{{ expanded ? '收起' : '展开' }}</view
    ><view v-if="expanded"
      ><view v-for="p in contract.sections" :key="p.title" class="sub">{{ p.title }}　{{ p.text }}</view
      ><view class="sub">{{ contract.provider }}</view></view
    ><template v-if="!granted"
      ><view class="line" @click="accepted = !accepted"
        ><checkbox color="#b50020" :checked="accepted" /> 我已阅读并同意《声纹授权协议》</view
      ><button :disabled="!accepted || s.lab" @click="s.run(grant)">单独授权</button></template
    ><template v-else
      ><template v-if="!s.lab"
        ><input v-model="name" maxlength="30" placeholder="音色名称" /><textarea
          v-model="words"
          maxlength="1000"
          placeholder="填写录音中实际朗读的文字"
        /><button @click="record">{{ recording ? '结束录音' : file ? '重新录制' : '开始录音' }}</button
        ><button class="red" :disabled="!file" @click="s.run(upload)">提交克隆</button></template
      ><view class="sub">{{ progress }}</view
      ><button class="link" @click="revoke">撤回授权并申请删除</button></template
    ></view
  >
</template>
