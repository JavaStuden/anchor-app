<script setup lang="ts">
import { ref, computed, reactive, onMounted, watch } from 'vue'
import { onBackPress } from '@dcloudio/uni-app'
import { useStudio } from '../../services/studio'
import { secondsText, uniqueId, type Script } from '../../services/model'
import VoicePreview from './VoicePreview.vue'
import RoomPanel from './RoomPanel.vue'
import ClonePanel from './ClonePanel.vue'
const s = useStudio(),
  mine = ref(false),
  panel = ref(''),
  register = ref(false),
  legalAccepted = ref(false),
  auth = reactive({ username: '', name: '', password: '' }),
  code = ref(''),
  card = ref(''),
  room = ref(''),
  text = ref('多少钱'),
  draft = ref<any>({}),
  edit = ref<Script>({ id: '', title: '', text: '', updated: 0 })
const clone = (v: any) => JSON.parse(JSON.stringify(v))
const sections = [
  ['welcome', '欢迎进场'],
  ['follow', '感谢关注'],
  ['likes', '感谢点赞'],
]
const status = computed(() =>
  s.state.interrupted
    ? '音频中断'
    : (
        {
          idle: '等待开始',
          monitor: '仅互动',
          playing: '播报中',
          paused: '主话术已暂停',
          preparing: '正在加载',
        } as any
      )[s.state.status] || (s.role ? '已连接' : '未连接'),
)
const role = computed(() =>
  s.role === 'speaker' ? '发声端' : s.role === 'controller' ? '控制端' : '选择设备角色',
)
const remain = computed(() =>
  s.wallet.has_unlimited ? '不限时' : secondsText(s.wallet.remaining_seconds),
)
const features = computed(() => [
  ['系统声音', '用别人的声音', s.voice && !s.voice.custom ? s.voice.name : '选择模板音色', 'wave'],
  ['自己的声音', '用自己的声音', s.voice?.custom ? s.voice.name : '录制专属音色', 'mic'],
  ['话术管理', '要直播的内容', s.script?.title || '添加一段话术', 'page'],
  ['设备管理', '用哪台设备', s.role ? role.value + ' · ' + s.device?.code : '设置双机配对', 'phone'],
])
function show(name = '') {
  panel.value = name
  s.error = ''
  if (name === '互动设置' || name === '播放设置') draft.value = clone(s.settings)
  if (name === '直播间') room.value = s.room
  if (name === '设备管理') code.value = ''
  uni.pageScrollTo({ scrollTop: 0, duration: 0 })
}
function back() {
  show(panel.value === '编辑话术' ? '话术管理' : '')
}
onBackPress(() => {
  if (!panel.value) return false
  back()
  return true
})
function modify(x?: Script) {
  edit.value = x ? clone(x) : { id: '', text: '', title: '', updated: 0 }
  show('编辑话术')
}
function availableVoices(id: string) {
  const names = s.voices
    .filter((v) =>
      s.files.some(
        (f) =>
          f.script_id === id &&
          f.voice_id === v.id &&
          f.current_text &&
          f.segments > 0 &&
          f.status === 'done',
      ),
    )
    .map((v) => v.name)
  return names.length ? '已有音色 · ' + names.join('、') : ''
}
function confirmDelete(x: Script) {
  uni.showModal({
    title: '删除这段话术？',
    content: '关联的预生成音频也会删除。',
    confirmColor: '#b50020',
    success: (r) => {
      if (r.confirm) s.run(() => s.remove(x))
    },
  })
}
async function finish(fn: () => unknown, next = '') {
  if (await s.run(fn)) show(next)
}
function apply() {
  const d = draft.value,
    a = d.auxiliary
  if (panel.value === '播放设置')
    return finish(() =>
      s.save({
        speechRate: d.speechRate,
        appVolume: d.appVolume,
        scriptLoop: d.scriptLoop,
        scriptLoopMode: d.scriptLoopMode,
        autoSpeechPauses: d.autoSpeechPauses,
      }),
    )
  const aux: any = {}
  for (const [k] of sections) {
    aux[k] = { enabled: a[k].enabled, text: a[k].text }
  }
  aux.welcome.alternate = !!a.welcome.alternate
  aux.welcome.interval = Number(a.welcome.interval)
  aux.welcome.intervalDraft = String(aux.welcome.interval)
  aux.questions = {
    enabled: a.questions.enabled,
    mobileTextReply: !!a.questions.mobileTextReply,
    rules: a.questions.rules.map((x: any) => ({
      ...x,
      id: x.id || uniqueId(),
      cursor: x.cursor || 0,
      answers: x.answerDraft
        .split('\n')
        .map((v: string) => v.trim())
        .filter(Boolean),
    })),
  }
  return finish(() => s.save({ auxiliary: aux }))
}
function press() {
  if (!s.role) return show('设备管理')
  if ((!s.active || s.state.status === 'monitor') && (!s.selected || !s.ready(s.selected)))
    return show('话术管理')
  s.run(() =>
    s.control(
      !s.active || s.state.status === 'monitor'
        ? 'start'
        : s.state.status === 'paused'
          ? 'resume'
          : 'pause',
    ),
  )
}
function valueOfEvent(e: any) {
  return e.detail.value
}
function toggle(key: string, value: any) {
  draft.value[key] = value
}
function openLegal(type: 'agreement' | 'privacy') {
  uni.navigateTo({ url: '/pages/legal/index?type=' + type })
}
function runtimePrivacyAccepted() {
  // #ifdef APP-PLUS
  try {
    return plus.runtime.isAgreePrivacy()
  } catch {
    return false
  }
  // #endif
  // #ifndef APP-PLUS
  return true
  // #endif
}
function acceptRuntimePrivacy() {
  // #ifdef APP-PLUS
  if (!runtimePrivacyAccepted()) plus.runtime.agreePrivacy()
  // #endif
}
function login() {
  if (!legalAccepted.value) {
    s.warn('请先阅读并同意用户协议和隐私政策')
    return
  }
  acceptRuntimePrivacy()
  s.run(async () => {
    await s.login({ ...auth, username: auth.username.trim() }, register.value)
    auth.password = ''
  })
}
watch(
  () => s.account,
  (a) => {
    if (!a) {
      mine.value = false
      show()
      card.value = ''
      code.value = ''
      draft.value = {}
      edit.value = { id: '', title: '', text: '', updated: 0 }
    }
  },
)
onMounted(() => {
  legalAccepted.value = runtimePrivacyAccepted()
  if (legalAccepted.value) s.run(() => s.login())
})
</script>
<template>
  <view class="screen">
    <view v-if="!s.account" class="signin">
      <view class="brand">
        <view class="logo"><i v-for="n in 5" :key="n" /></view>
        智能体助播
      </view>
      <view class="intro">{{ register ? '创建直播账号' : '登录直播间' }}</view>
      <view class="muted">两台手机使用同一个账号，一台外放，一台控制。</view>
      <view class="sheet auth">
        <input v-model="auth.username" placeholder="账号" maxlength="40" />
        <input v-if="register" v-model="auth.name" placeholder="昵称" maxlength="40" />
        <input
          v-model="auth.password"
          password
          placeholder="密码（至少 8 位）"
          maxlength="128"
          @confirm="login"
        />
        <view class="legal-consent">
          <checkbox
            color="#b50020"
            :checked="legalAccepted"
            @click="legalAccepted = !legalAccepted"
          />
          <text>我已阅读并同意</text>
          <text class="legal-link" @click.stop="openLegal('agreement')">《用户协议》</text>
          <text>和</text>
          <text class="legal-link" @click.stop="openLegal('privacy')">《隐私政策》</text>
        </view>
        <button class="red" :disabled="s.busy || !legalAccepted" @click="login">
          {{ register ? '注册并登录' : '登录' }}
        </button>
        <button class="link" @click="register = !register">
          {{ register ? '已有账号，去登录' : '注册新账号' }}
        </button>
      </view>
    </view>
    <template v-else>
      <view class="top">
        <text v-if="panel" class="back" @click="back">‹</text>
        <text>{{ panel || (mine ? '我的' : '智能体助播') }}</text>
        <text class="right" @click="s.run(s.refresh)">刷新</text>
      </view>
      <view v-if="s.lab" class="lab">本机联调 · 系统语音演示，未接入真实直播间</view>
      <template v-if="!panel && !mine">
        <view class="row head">
          <text class="bold" @click="show('直播间')">
            {{ s.platform === 'douyin' ? '抖音' : '视频号' }} · {{ s.room || '绑定直播间' }} 〉
          </text>
          <text class="pill" :class="{ live: s.active }">{{ status }}</text>
        </view>
        <view class="grid">
          <view v-for="f in features" :key="f[0]" class="sheet tile" @click="show(f[0])">
            <view class="row">
              <view class="symbol" :class="f[3]"><i v-for="i in 5" :key="i" /></view>
              <text class="arrow">›</text>
            </view>
            <view class="bold">{{ f[1] }}</view>
            <view class="muted cut">{{ f[2] }}</view>
          </view>
        </view>
        <view class="sheet row balance" @click="show('算力卡')">
          <text>剩余算力</text>
          <text class="value">{{ remain }}　›</text>
        </view>
        <view class="sheet">
          <view class="row">
            <text class="bold">{{ s.state.script_title || s.script?.title || '主话术' }}</text>
            <text class="accent" @click="show('播放设置')">播放设置 ›</text>
          </view>
          <view class="sub">
            {{
              s.active
                ? '当前分段 ' + secondsText(s.state.cursor / 1000)
                : s.ready(s.selected)
                  ? '音频已就绪'
                  : '等待生成音频'
            }}　·　{{ s.settings.speechRate }} 倍速　·　音量 {{ s.settings.appVolume }}%
          </view>
          <view class="row line" @click="show('互动设置')">
            <text class="bold">自动互动</text>
            <text class="muted">
              {{ s.state.monitor ? '正在监听' : s.room ? '已绑定直播间' : '尚未绑定' }}　›
            </text>
          </view>
          <view class="tags">
            <text v-for="x in sections" :key="x[0]" :class="{ on: s.settings.auxiliary[x[0]].enabled }">
              {{ x[1] }}
            </text>
            <text :class="{ on: s.settings.auxiliary.questions.enabled }">评论问答</text>
          </view>
          <button
            v-if="s.role && !s.active && s.room"
            class="link"
            @click="s.run(() => s.control('monitor_on'))"
          >
            只开启互动
          </button>
        </view>
        <view v-if="s.lab" class="sheet">
          <view class="bold">模拟观众互动</view>
          <input v-model="text" placeholder="输入测试评论" />
          <view class="actions">
            <button
              v-for="p in [
                ['enter', '进场'],
                ['follow', '关注'],
                ['like', '点赞'],
                ['comment', '评论'],
              ]"
              :key="p[0]"
              @click="s.run(() => s.simulate(p[0], text))"
            >
              {{ p[1] }}
            </button>
          </view>
        </view>
        <view class="sheet">
          <view class="bold">播放记录</view>
          <view v-for="(l, i) in s.logs.slice(0, 8)" :key="i" class="sub">{{ l }}</view>
        </view>
      </template>
      <template v-else-if="!panel">
        <view class="sheet">
          <view class="title">{{ s.account.name }}</view>
          <view class="sub">账号　{{ s.account.username }}</view>
          <view class="row line" @click="show('算力卡')">
            算力卡兑换
            <text class="value">{{ remain }}　›</text>
          </view>
        </view>
        <view class="sheet">
          <view class="bold">核心功能配置</view>
          <view
            v-for="n in ['直播间', '设备管理', '话术管理', '互动设置', '播放设置', '自己的声音']"
            :key="n"
            class="row line"
            @click="show(n)"
          >
            {{ n === '自己的声音' ? '声纹授权与管理' : n }}
            <text class="arrow">›</text>
          </view>
        </view>
        <view class="sheet">
          <view class="bold">协议与隐私</view>
          <view class="row line" @click="openLegal('agreement')">
            用户协议
            <text class="arrow">›</text>
          </view>
          <view class="row line" @click="openLegal('privacy')">
            隐私政策
            <text class="arrow">›</text>
          </view>
        </view>
        <button class="plain" @click="s.run(s.logout)">退出登录</button>
      </template>
      <template v-else-if="panel === '设备管理'">
        <view v-if="s.role" class="sheet">
          <view class="bold">本机为{{ role }} · {{ status }}</view>
          <view class="digits">{{ s.device?.code }}</view>
          <view class="sub">
            {{
              s.role === 'speaker'
                ? '在另一台手机登录同一账号，输入上方配对码。请先在前台开始播报。'
                : '已配对，声音只从发声端播放。'
            }}
          </view>
          <button class="plain" @click="s.run(() => s.control('release'))">
            {{ s.role === 'speaker' ? '结束并断开发声端' : '断开控制端' }}
          </button>
        </view>
        <template v-else>
          <view class="sheet">
            <view class="title">这台手机负责外放</view>
            <view class="sub">放在直播间，使用手机扬声器播放话术和互动语音。</view>
            <button class="red" @click="s.run(() => s.connect())">启用发声端</button>
          </view>
          <view class="sheet">
            <view class="title">这台手机负责控制</view>
            <view class="sub">先在另一台手机启用发声端，再输入配对码。</view>
            <input v-model="code" type="number" maxlength="6" placeholder="六位配对码" />
            <button @click="finish(() => s.connect(String(code)))">连接发声端</button>
          </view>
        </template>
      </template>
      <template v-else-if="panel === '话术管理'">
        <view class="actions">
          <button class="red" @click="modify()">新增话术</button>
          <button @click="s.run(() => s.generate(s.scripts.map((x) => x.id)))">全部生成</button>
        </view>
        <view v-if="s.batch.id" class="sheet row">
          已生成 {{ s.batch.done }} / {{ s.batch.total }}　失败 {{ s.batch.failed }}
          <text v-if="s.batch.cancel_available" class="accent" @click="s.run(s.cancel)">取消任务</text>
        </view>
        <view v-if="!s.scripts.length" class="sheet muted">添加话术并生成音频后即可播报。</view>
        <view v-for="x in s.scripts" :key="x.id" class="sheet">
          <view class="row">
            <text class="bold">{{ x.id === s.selected ? '✓ ' : '' }}{{ x.title }}</text>
            <text class="accent">{{ s.ready(x.id) ? '已就绪' : '待生成' }}</text>
          </view>
          <view class="excerpt">{{ x.text }}</view>
          <view class="sub">{{ availableVoices(x.id) }}</view>
          <view class="actions">
            <button @click="modify(x)">编辑</button>
            <button @click="confirmDelete(x)">删除</button>
            <button @click="s.run(() => s.generate([x.id]))">生成</button>
            <button class="red" @click="finish(() => s.saveScript(x, true))">
              {{ s.active ? '切播' : '选用' }}
            </button>
          </view>
        </view>
      </template>
      <view v-else-if="panel === '编辑话术'" class="sheet">
        <input v-model="edit.title" maxlength="160" placeholder="话术标题" />
        <textarea
          v-model="edit.text"
          class="long"
          :maxlength="-1"
          placeholder="输入直播时要播放的内容"
        />
        <view class="sub">{{ edit.text.length }} 字 · 内容修改后需重新生成音频</view>
        <button class="red" @click="finish(() => s.saveScript(edit), '话术管理')">保存话术</button>
      </view>
      <template v-else-if="panel === '系统声音' || panel === '自己的声音'">
        <view
          v-for="v in s.voices.filter((x) => x.custom === (panel === '自己的声音'))"
          :key="v.id"
          class="sheet row"
        >
          <view>
            <text class="bold">{{ v.name }}</text>
            <VoicePreview :path="v.preview" :lab="s.lab" />
          </view>
          <button
            class="small"
            @click="finish(() => s.save({ ttsVoiceId: v.id, voice: 'qwen-' + v.id }))"
          >
            {{ s.voiceId === v.id ? '已选用' : '选用' }}
          </button>
        </view>
        <ClonePanel v-if="panel === '自己的声音'" />
      </template>
      <template v-else-if="panel === '直播间'">
        <view class="sheet">
          <view class="actions">
            <button
              v-for="p in [
                ['douyin', '抖音'],
                ['wechat', '视频号'],
              ]"
              :key="p[0]"
              :class="{ red: s.settings.livePlatform === p[0] }"
              :disabled="p[0] === 'wechat' && !s.account.video_live_authorized"
              @click="s.run(() => s.save({ livePlatform: p[0] }))"
            >
              {{ p[1] }}
            </button>
          </view>
          <view class="sub">
            {{ s.room ? '当前直播间 ' + s.room : '尚未绑定直播间'
            }}{{ s.account.video_live_authorized ? '' : ' · 视频号需先获得授权' }}
          </view>
          <template v-if="s.platform === 'douyin'">
            <input v-model="room" placeholder="抖音直播间 ID 或直播链接" />
            <button class="red" @click="finish(() => s.bind(room))">绑定直播间</button>
            <button v-if="s.room" class="link" @click="s.run(() => s.bind(''))">解除房间关联</button>
          </template>
        </view>
        <RoomPanel :key="s.platform" />
      </template>
      <template v-else-if="panel === '算力卡'">
        <view class="sheet">
          <view class="muted">剩余算力</view>
          <view class="digits">{{ remain }}</view>
          <input v-model="card" placeholder="输入算力卡兑换码" />
          <button
            class="red"
            @click="
              s.run(async () => {
                await s.redeem(card)
                card = ''
              })
            "
          >
            立即兑换
          </button>
        </view>
        <view v-for="c in s.wallet.cards" :key="c.id" class="sheet">
          <view class="row bold">
            {{ c.plan_label }}
            <text>
              {{
                c.suspended
                  ? '暂停使用'
                  : c.expires && c.expires < Date.now()
                    ? '已过期'
                    : c.unlimited
                      ? '不限时'
                      : secondsText(c.remaining)
              }}
            </text>
          </view>
          <view class="sub">
            {{ c.expires ? '有效期至 ' + new Date(c.expires).toLocaleDateString() : '长期有效' }}
          </view>
        </view>
      </template>
      <template v-else-if="panel === '播放设置'">
        <view class="sheet">
          <view class="row">
            语速
            <text>{{ draft.speechRate }} 倍</text>
          </view>
          <slider
            :value="Math.round(draft.speechRate * 100)"
            :min="50"
            :max="200"
            :step="5"
            activeColor="#b50020"
            @change="toggle('speechRate', valueOfEvent($event) / 100)"
          />
          <view class="row">
            音量
            <text>{{ draft.appVolume }}%</text>
          </view>
          <slider
            :value="draft.appVolume"
            activeColor="#b50020"
            @change="toggle('appVolume', valueOfEvent($event))"
          />
          <view class="row line">
            循环播放
            <switch
              color="#b50020"
              :checked="draft.scriptLoop"
              @change="toggle('scriptLoop', valueOfEvent($event))"
            />
          </view>
          <view v-if="draft.scriptLoop" class="row line">
            多段话术随机轮播
            <switch
              color="#b50020"
              :checked="draft.scriptLoopMode === 'random'"
              @change="toggle('scriptLoopMode', valueOfEvent($event) ? 'random' : 'single')"
            />
          </view>
          <view v-if="!s.lab" class="row line">
            生成音频时自动停顿
            <switch
              color="#b50020"
              :checked="draft.autoSpeechPauses"
              @change="toggle('autoSpeechPauses', valueOfEvent($event))"
            />
          </view>
        </view>
        <button class="red" @click="apply">保存播放设置</button>
      </template>
      <template v-else-if="panel === '互动设置'">
        <view class="sub">用 {昵称} 插入观众名字。暂停主话术时仍会播放互动。</view>
        <view v-for="x in sections" :key="x[0]" class="sheet">
          <view class="row bold">
            {{ x[1] }}
            <switch
              color="#b50020"
              :checked="draft.auxiliary[x[0]].enabled"
              @change="draft.auxiliary[x[0]].enabled = valueOfEvent($event)"
            />
          </view>
          <textarea v-model="draft.auxiliary[x[0]].text" maxlength="500" placeholder="播报内容" />
          <view v-if="x[0] === 'welcome'" class="row line">
            每行一条，轮流欢迎
            <switch
              color="#b50020"
              :checked="!!draft.auxiliary.welcome.alternate"
              @change="draft.auxiliary.welcome.alternate = valueOfEvent($event)"
            />
          </view>
          <view v-if="x[0] === 'welcome'" class="sub">
            每条欢迎播完后间隔 {{ draft.auxiliary.welcome.interval }} 秒
            <slider
              :min="30"
              :max="40"
              :value="draft.auxiliary.welcome.interval"
              activeColor="#b50020"
              @change="draft.auxiliary.welcome.interval = valueOfEvent($event)"
            />
          </view>
        </view>
        <view class="sheet">
          <view class="row bold">
            评论问答
            <switch
              color="#b50020"
              :checked="draft.auxiliary.questions.enabled"
              @change="draft.auxiliary.questions.enabled = valueOfEvent($event)"
            />
          </view>
          <view v-if="!s.lab" class="row line">
            同时用已绑定的主播号发文字
            <switch
              color="#b50020"
              :checked="!!draft.auxiliary.questions.mobileTextReply"
              @change="draft.auxiliary.questions.mobileTextReply = valueOfEvent($event)"
            />
          </view>
          <view v-for="(r, i) in draft.auxiliary.questions.rules" :key="i" class="line">
            <input v-model="r.keywords" placeholder="关键词，用逗号分隔" />
            <textarea v-model="r.answerDraft" maxlength="2000" placeholder="每行一条回复" />
            <text class="accent" @click="draft.auxiliary.questions.rules.splice(i, 1)">移除此规则</text>
          </view>
          <button @click="draft.auxiliary.questions.rules.push({ keywords: '', answerDraft: '' })">
            添加问答
          </button>
        </view>
        <button class="red" @click="apply">保存互动设置</button>
      </template>
      <view v-if="!panel" class="dock">
        <view v-if="!mine" class="actions">
          <button class="red" @click="press">
            {{
              !s.active || s.state.status === 'monitor'
                ? '开始播报'
                : s.state.status === 'paused'
                  ? '继续播报'
                  : '暂停主话术'
            }}
          </button>
          <button :disabled="!s.role" @click="s.run(() => s.control('stop'))">结束直播</button>
        </view>
        <view class="nav">
          <view :class="{ accent: !mine }" @click="mine = false">
            <view class="broadcast">◉</view>
            直播
          </view>
          <view :class="{ accent: mine }" @click="mine = true">
            <view class="person" />
            我的
          </view>
        </view>
      </view>
    </template>
    <view v-if="s.error" class="notice" @click="s.error = ''">{{ s.error }}　×</view>
  </view>
</template>
<style src="./studio.css"></style>
