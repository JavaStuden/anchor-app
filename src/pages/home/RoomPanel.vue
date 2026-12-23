<script setup lang="ts">
import { computed, ref, onUnmounted } from 'vue'
import { useStudio } from '../../services/studio'
import { request, getRoomImage } from '../../services/api'
const s = useStudio(),
  scan = ref(false),
  picture = ref(''),
  message = ref(''),
  ready = ref(false),
  platform = s.platform
const root = '/api/account/' + (platform === 'video' ? 'video' : 'douyin-anchor') + '/'
const name = computed(() => (platform === 'video' ? '视频号' : '抖音'))
let timer: ReturnType<typeof setTimeout> | undefined,
  busy = false,
  disposed = false
function stop() {
  clearTimeout(timer)
  picture.value = ''
  scan.value = false
  ready.value = false
}
onUnmounted(() => {
  disposed = true
  stop()
})
async function refresh() {
  if (busy || disposed || !scan.value) return
  busy = true
  clearTimeout(timer)
  try {
    const status = await request(root + 'status')
    if (disposed || !scan.value) return
    ready.value =
      platform === 'video' ? !!status.room_id && !status.binding_mismatch : status.discovery === 'found'
    if (ready.value) {
      picture.value = ''
      message.value = '已识别直播间，请确认绑定'
      return
    }
    message.value = status.binding_mismatch
      ? '主播身份与原绑定不一致，请检查登录账号'
      : status.verification
        ? '请用本人账号完成平台验证'
        : status.discovery === 'offline'
          ? '未开播，请开播后再刷新'
          : '用开播账号扫码，登录后保持直播间在线。'
    const img = await getRoomImage(platform, platform === 'douyin' && !!status.login_qr)
    if (!disposed && scan.value) picture.value = img
  } catch (e: any) {
    message.value = e.message
    picture.value = ''
  } finally {
    busy = false
    if (!disposed && scan.value && !ready.value) timer = setTimeout(refresh, 3500)
  }
}
async function begin() {
  if (s.active) throw Error('请先结束播报')
  stop()
  await request(root + (platform === 'video' ? 'start' : 'scan'), {})
  if (disposed) return
  scan.value = true
  await refresh()
}
async function bind() {
  if (s.active) throw Error('请先结束播报')
  const r = await request(root + 'bind', {})
  stop()
  await s.refresh()
  if (platform === 'douyin' && r.verified && r.room_id === s.room)
    await s.save({ auxiliary: { questions: { douyinAnchorRoom: r.room_id } } })
  message.value = '已绑定 ' + s.room
}
function unbind() {
  uni.showModal({
    title: '解除主播账号绑定？',
    content: '此操作将断开主播后台并解除当前房间关联。',
    success: (r) => {
      if (r.confirm)
        s.run(async () => {
          if (s.active) throw Error('请先结束播报')
          stop()
          await request(root + 'stop', {})
          if (platform === 'douyin' && s.room) await s.bind('')
          await s.refresh()
          message.value = '已断开'
        })
    },
  })
}
</script>
<template>
  <view v-if="!s.lab" class="sheet"
    ><view class="bold">{{ name }}主播后台</view
    ><view class="sub">{{ message || '扫码确认主播身份后，可绑定当前直播间。' }}</view
    ><template v-if="scan"
      ><image
        v-if="picture"
        style="width: 100%; margin-top: 12px"
        mode="widthFix"
        :src="picture"
      /><button v-if="ready" class="red" @click="s.run(bind)">确认绑定直播间</button
      ><view class="actions"
        ><button @click="refresh">刷新画面</button><button @click="stop">关闭画面</button></view
      ></template
    ><button v-else @click="s.run(begin)">扫码连接{{ name }}</button
    ><button v-if="s.room || scan" class="link" @click="unbind">断开并解除绑定</button></view
  >
</template>
