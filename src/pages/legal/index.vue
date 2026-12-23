<script setup lang="ts">
import { computed, ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'

const type = ref<'agreement' | 'privacy'>('privacy')
onLoad((query) => {
  type.value = query?.type === 'agreement' ? 'agreement' : 'privacy'
  uni.setNavigationBarTitle({
    title: type.value === 'agreement' ? '用户协议' : '隐私政策',
  })
})

const source = computed(() =>
  type.value === 'agreement'
    ? '/static/legal/user-agreement.html'
    : '/static/legal/privacy-policy.html',
)
</script>

<template>
  <web-view :src="source" />
</template>
