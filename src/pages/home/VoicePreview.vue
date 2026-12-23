<script setup lang="ts">
import { onUnmounted, ref } from 'vue'
import { useStudio } from '../../services/studio'
import { base, nativeSession } from '../../services/api'
const props = defineProps<{ path: string; lab: boolean }>(),
  s = useStudio(),
  playing = ref(false)
let audio: UniApp.InnerAudioContext | undefined
let transfer: UniApp.DownloadTask | undefined
function stop() {
  transfer?.abort()
  transfer = undefined
  audio?.destroy()
  audio = undefined
  playing.value = false
}
onUnmounted(stop)
function play() {
  if (playing.value) {
    stop()
    return
  }
  if (s.active || s.role === 'speaker') {
    s.warn('请在空闲设备试听')
    return
  }
  if (!/^\/api\/voices\/[a-zA-Z0-9_-]+\/preview$/.test(props.path)) return
  playing.value = true
  transfer = uni.downloadFile({
    url: base + props.path,
    header: base && nativeSession() ? { Cookie: 'anchor_account=' + nativeSession() } : {},
    success: (r) => {
      if (!playing.value) return
      if (r.statusCode !== 200) {
        stop()
        s.warn('暂未取得试听音频')
        return
      }
      const x = uni.createInnerAudioContext()
      audio = x
      x.onEnded(stop)
      x.onError(() => {
        stop()
        s.warn('试听音频无法播放')
      })
      x.src = r.tempFilePath
      x.play()
    },
    fail: () => {
      if (playing.value) {
        stop()
        s.warn('无法加载试听音频')
      }
    },
  })
}
</script>
<template>
  <view v-if="path && !lab" class="accent sub" @click.stop="play">
    {{ playing ? '停止试听' : '试听音色' }}
  </view>
</template>
