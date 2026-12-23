import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { request, ApiError } from './api'
import {
  defaults,
  uniqueId,
  choosePreload,
  roomNumber,
  type Script,
  type Preload,
  type Receiver,
  type Voice,
  type Platform,
  type Action,
} from './model'
// #ifdef H5
import { BrowserSpeaker } from './browser'
// #endif
// #ifdef APP-PLUS
import { NativeSpeaker } from './native'
// #endif
export const useStudio = defineStore('studio', () => {
  const account = ref<any>(),
    wallet = ref<any>({}),
    settings = ref(defaults({})),
    lab = ref(false),
    revision = ref(''),
    scriptUpdated = ref(0)
  const voices = ref<Voice[]>([]),
    scripts = ref<Script[]>([]),
    selected = ref(''),
    files = ref<Preload[]>([]),
    batch = ref<any>({})
  const role = ref<'speaker' | 'controller' | ''>(''),
    device = ref<Receiver>(),
    state = ref<any>({}),
    logs = ref<string[]>([]),
    busy = ref(false),
    error = ref('')
  const platform = computed<Platform>(
    () => device.value?.platform || (settings.value.livePlatform === 'wechat' ? 'video' : 'douyin'),
  )
  const room = computed(() => settings.value.auxiliary.rooms?.[platform.value]?.room || '')
  const voiceId = computed(
    () => settings.value.ttsVoiceId || String(settings.value.voice || '').replace(/^qwen-/, ''),
  )
  const voice = computed(() => voices.value.find((v) => v.id === voiceId.value)),
    script = computed(() => scripts.value.find((v) => v.id === selected.value))
  const active = computed(() =>
    ['playing', 'paused', 'preparing', 'monitor'].includes(state.value.status),
  )
  let engine: { open(): void; send(a: Action, s?: string): void; close(): void } | undefined,
    watch: ReturnType<typeof setInterval> | undefined,
    polling = false,
    lastWallet = 0,
    commandId = 0
  function log(msg: string) {
    if (!msg || logs.value[0]?.endsWith('  ' + msg)) return
    logs.value = [new Date().toTimeString().slice(0, 8) + '  ' + msg, ...logs.value].slice(0, 30)
  }
  function warn(msg: string) {
    error.value = msg
    log(msg)
    uni.showToast({ title: msg, icon: 'none', duration: 2500 })
  }
  function reset() {
    clearInterval(watch)
    engine?.close()
    engine = undefined
    account.value = undefined
    role.value = ''
    device.value = undefined
    state.value = {}
    logs.value = []
    settings.value = defaults({})
    scripts.value = []
    files.value = []
    voices.value = []
    batch.value = {}
    wallet.value = {}
    commandId = 0
    lab.value = false
  }
  async function run(fn: () => unknown) {
    if (busy.value) {
      uni.showToast({ title: '请等待当前操作完成', icon: 'none' })
      return false
    }
    busy.value = true
    error.value = ''
    try {
      await fn()
      return true
    } catch (e: any) {
      if (e instanceof ApiError && e.status === 401 && account.value) reset()
      warn(e.message || '操作失败')
      return false
    } finally {
      busy.value = false
    }
  }
  function ready(id: string) {
    return choosePreload(files.value, id, voiceId.value, settings.value.autoSpeechPauses)
  }

  function mergeProfile(base: any, patch: any): any {
    if (
      !base ||
      !patch ||
      typeof base !== 'object' ||
      typeof patch !== 'object' ||
      Array.isArray(base) ||
      Array.isArray(patch)
    )
      return patch
    const result = { ...base }
    for (const [key, value] of Object.entries(patch)) {
      result[key] =
        value &&
        typeof value === 'object' &&
        !Array.isArray(value) &&
        result[key] &&
        typeof result[key] === 'object' &&
        !Array.isArray(result[key])
          ? mergeProfile(result[key], value)
          : value
    }
    return result
  }

  function localVolumeKey() {
    return account.value?.id ? `anchor-app-volume:${account.value.id}` : ''
  }

  function readLocalVolume() {
    const key = localVolumeKey()
    if (!key) return undefined
    const value = Number(uni.getStorageSync(key))
    return Number.isFinite(value) && value >= 0 && value <= 100 ? value : undefined
  }

  function writeLocalVolume(value: unknown) {
    const key = localVolumeKey()
    const volume = Number(value)
    if (key && Number.isFinite(volume) && volume >= 0 && volume <= 100)
      uni.setStorageSync(key, volume)
  }

  function applyAccountSnapshot(v: any) {
    account.value = v.account
    wallet.value = v.wallet || wallet.value
    lab.value = false
    const profile = defaults(v.profile || {})
    const localVolume = readLocalVolume()
    if (localVolume !== undefined) profile.appVolume = localVolume
    settings.value = profile
    revision.value = ''
  }

  async function refreshProfile() {
    const v = await request('/api/account/me')
    applyAccountSnapshot(v)
  }
  async function library() {
    // Scripts are the core library. Preloads and the latest batch are auxiliary
    // and must not blank the whole screen when an older server omits one route.
    const p = await request('/api/scripts')
    const x = p.profiles.find((x: any) => x.owner_id === account.value.id)
    scripts.value = x?.scripts || []
    selected.value = x?.active_script_id || scripts.value[0]?.id || ''
    scriptUpdated.value = Number(x?.active_updated || 0)
    const [preloads, latest] = await Promise.allSettled([
      request('/api/live-preloads'),
      request('/api/live-preload-batches/latest'),
    ])
    if (preloads.status === 'fulfilled') files.value = preloads.value.preloads || []
    else {
      files.value = []
      if (preloads.reason?.status !== 401) log('预生成音频列表暂时不可用')
      else throw preloads.reason
    }
    if (latest.status === 'fulfilled') batch.value = latest.value || {}
    else {
      batch.value = {}
      if (latest.reason?.status !== 401) log('生成任务状态暂时不可用')
      else throw latest.reason
    }
  }
  async function refresh() {
    await refreshProfile()
    await library()
    const [config, currentWallet] = await Promise.allSettled([
      request('/api/config'),
      request('/api/account/wallet'),
    ])
    if (config.status === 'fulfilled') voices.value = config.value.voices || []
    else if (config.reason?.status === 401) throw config.reason
    else log('声音列表暂时不可用')
    if (currentWallet.status === 'fulfilled') wallet.value = currentWallet.value
    else if (currentWallet.reason?.status === 401) throw currentWallet.reason
  }
  async function login(body?: any, register = false) {
    if (body) await request('/api/account/' + (register ? 'register' : 'login'), body)
    let me
    try {
      me = await request('/api/account/me')
    } catch (e: any) {
      if (!body && e.status === 401) return
      throw e
    }
    applyAccountSnapshot(me)
    await refresh()
    log('已同步账号和话术')
    clearInterval(watch)
    watch = setInterval(poll, 1450)
  }
  async function logout() {
    if (role.value === 'speaker') throw Error('请先在设备管理中断开发声端')
    await request('/api/account/logout', {})
    reset()
  }
  async function redeem(code: string) {
    if (!code.trim()) throw Error('请输入兑换码')
    await request('/api/account/redeem', { code: code.trim() })
    wallet.value = await request('/api/account/wallet')
    log('兑换成功')
    uni.showToast({ title: '兑换成功' })
  }
  async function save(patch: any) {
    if (patch.livePlatform && role.value) throw Error('切换平台前请先断开设备')
    if (
      active.value &&
      (patch.ttsVoiceId ||
        (patch.autoSpeechPauses !== undefined &&
          patch.autoSpeechPauses !== settings.value.autoSpeechPauses))
    )
      throw Error('请先结束本场再更换音色或停顿设置')
    const next = mergeProfile(settings.value, patch)
    if (patch.appVolume !== undefined) writeLocalVolume(patch.appVolume)
    const persisted: any = {}
    for (const key of [
      'auxiliary',
      'habits',
      'speakingHabits',
      'speechRate',
      'autoSpeechPauses',
      'ttsVoiceId',
      'voice',
      'scriptLoop',
      'scriptLoopMode',
      'scriptLoopIds',
      'scriptLoopRemaining',
      'livePlatform',
      'liveSpeechMode',
    ])
      if (next[key] !== undefined) persisted[key] = next[key]
    await request('/api/account/profile', persisted, 'PUT')
    await refreshProfile()
    if (role.value && active.value) await control('sync_settings')
    log('设置已保存')
  }
  async function bind(id: string) {
    if (active.value) throw Error('请先结束本场播报')
    const path = '/api/live-events/douyin/bind'
    if (id) await request(path, { room_id: roomNumber(id) })
    else await request(path + '?room_id=' + encodeURIComponent(room.value), undefined, 'DELETE')
    await refreshProfile()
  }
  async function saveScript(x: Script, selectOnly = false) {
    const id = x.id || uniqueId()
    if (!x.title.trim() || !x.text.trim()) throw Error('请填写标题和内容')
    if (selectOnly) {
      if (active.value && !ready(id)) throw Error('切播前需要先生成音频')
      const now = Math.max(Date.now(), scriptUpdated.value + 1)
      await request('/api/scripts/sync', {
        profiles: [
          { owner_id: account.value.id, active_script_id: id, active_updated: now, scripts: [] },
        ],
      })
    } else {
      if (active.value && x.id === state.value.script_id)
        throw Error('当前话术正在播放，请先切播或结束')
      const now = Math.max(Date.now(), Number(x.updated || 0) + 1, scriptUpdated.value + 1)
      const next = scripts.value.map((item) =>
        item.id === id
          ? { ...item, title: x.title.trim(), text: x.text.trim(), updated: now }
          : item,
      )
      if (!next.some((item) => item.id === id))
        next.push({ id, title: x.title.trim(), text: x.text.trim(), updated: now })
      await request('/api/scripts/sync', {
        profiles: [
          {
            owner_id: account.value.id,
            active_script_id: id,
            active_updated: now,
            scripts: next,
          },
        ],
      })
    }
    await library()
    if (selectOnly && active.value && ready(id)) await control('select_script', id)
    log(selectOnly ? '已选择话术' : '话术已保存')
  }
  async function remove(x: Script) {
    if (active.value) throw Error('请先结束播报')
    await request('/api/scripts/' + account.value.id + '/' + x.id, undefined, 'DELETE')
    await library()
  }
  async function generate(ids: string[]) {
    if (!voice.value) throw Error('请先选择声音')
    if (!ids.length) throw Error('请先添加话术')
    if (ids.length > 50) throw Error('单批最多 50 段，请分批生成')
    batch.value = await request('/api/live-preload-batches', {
      script_ids: ids,
      voice_id: voiceId.value,
      speed_percent: 100,
      shared_audio: true,
      auto_pauses: settings.value.autoSpeechPauses,
      spread_minutes: 0,
    })
    await library()
    log('已提交生成任务')
  }
  async function cancel() {
    await request(`/api/live-preload-batches/${batch.value.id}/cancel`, {})
    await library()
  }
  function update(s: any) {
    if (!s) return
    if (s.status !== state.value.status || s.script_id !== state.value.script_id)
      log(
        (
          {
            playing: '正在播放',
            preparing: '准备播放',
            paused: '主话术已暂停',
            idle: '设备就绪',
            monitor: '仅互动',
          } as any
        )[s.status] +
          ' ' +
          (s.script_title || ''),
      )
    if (s.message !== state.value.message) log(s.message)
    if (s.text_status !== state.value.text_status) log(s.text_status)
    if (s.interaction_state === 'received' && state.value.interaction_state !== 'received')
      log('互动语音插播')
    state.value = s
  }
  function detach() {
    engine?.close()
    engine = undefined
    device.value = undefined
    role.value = ''
    state.value = {}
    commandId = 0
    log('已断开设备')
  }
  async function connect(code?: string) {
    if (role.value) throw Error('请先断开当前设备')
    await refresh()
    if (code !== undefined) {
      if (!/^\d{6}$/.test(code)) throw Error('请输入六位配对码')
      const d = (await request('/api/account/remote/pair', { platform: platform.value, code })).receiver
      device.value = d
      role.value = 'controller'
      update(d.state)
      log('控制端已连接')
      return
    }
    const d = await request('/api/account/remote/receiver', {
      platform: platform.value,
      name: '直播间手机',
    })
    device.value = d
    role.value = 'speaker'
    try {
      // #ifdef H5
      engine = new BrowserSpeaker(d, update, warn, detach)
      // #endif
      // #ifdef APP-PLUS
      engine = new NativeSpeaker(d, update, warn, detach)
      // #endif
      if (!engine) throw Error('设备不支持发声')
      engine.open()
      log('发声端已连接')
    } catch (e) {
      await request('/api/account/remote/release', { platform: d.platform }, 'POST', d.key).catch(
        () => {},
      )
      detach()
      throw e
    }
  }
  async function control(
    action: Action,
    id = action === 'start' || action === 'select_script' ? selected.value : '',
  ) {
    const d = device.value
    if (!d) throw Error('请先设置发声端或连接控制端')
    if (action === 'start' || action === 'select_script') {
      await library()
      if (!ready(id)) throw Error('请先生成当前话术音频')
    }
    if (role.value === 'speaker') {
      engine?.send(action, id)
      return
    }
    if (action === 'release') {
      detach()
      return
    }
    const c = await request('/api/account/remote/command', {
      platform: d.platform,
      receiver_id: d.id,
      code: d.code,
      request_id: uniqueId(),
      action: action === 'start' ? 'select_script' : action,
      payload: { script_id: id, play: true },
    })
    commandId = c.id
    log('已发送遥控指令')
  }
  async function poll() {
    if (polling || !account.value) return
    polling = true
    try {
      const d = device.value
      if (role.value === 'controller' && d) {
        const r = await request('/api/account/remote/status?platform=' + d.platform)
        if (device.value?.id !== d.id) return
        if (!r.receiver?.online || r.receiver.id !== d.id) {
          detach()
          warn('发声端已离线')
          return
        }
        update(r.receiver.state)
        const c = r.last_command
        if (c && commandId === c.id && ['done', 'failed', 'expired'].includes(c.status)) {
          commandId = 0
          if (c.status === 'done') log(c.message)
          else warn(c.message || '指令未执行')
        }
      }
      if (batch.value.cancel_available || batch.value.running || batch.value.queued) await library()
      if (Date.now() - lastWallet > 15000) {
        lastWallet = Date.now()
        wallet.value = await request('/api/account/wallet')
      }
    } catch (e: any) {
      if (e.status === 401) {
        reset()
        warn('请重新登录')
      } else log('等待服务恢复')
    } finally {
      polling = false
    }
  }
  async function simulate(kind: string, text: string) {
    await request('/api/lab/event', { kind, text })
    log('已发送模拟互动')
  }
  return {
    account,
    wallet,
    settings,
    lab,
    voices,
    scripts,
    selected,
    files,
    batch,
    role,
    device,
    state,
    logs,
    busy,
    error,
    platform,
    room,
    voiceId,
    voice,
    script,
    active,
    run,
    warn,
    ready,
    refresh,
    login,
    logout,
    redeem,
    save,
    bind,
    saveScript,
    remove,
    generate,
    cancel,
    connect,
    control,
    simulate,
  }
})
