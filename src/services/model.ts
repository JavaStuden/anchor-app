export type Platform = 'douyin' | 'video'
export interface Script {
  id: string
  title: string
  text: string
  updated: number
}
export interface Preload {
  id: string
  script_id: string
  voice_id: string
  speed_percent: number
  auto_pauses: boolean
  current_text: boolean
  status: string
  segments: number
  job_id: string
  error: string
}
export interface Voice {
  id: string
  name: string
  preview: string
  custom: boolean
}
export interface Receiver {
  id: string
  code: string
  key?: string
  platform: Platform
  online: boolean
  state: any
}
export interface Plan {
  track: string
  script: string
  voice: string
  speed: number
  volume: number
  loop: boolean
  pool: { id: string; count: number; speed: number }[]
}
export type Action =
  | 'start'
  | 'pause'
  | 'resume'
  | 'stop'
  | 'sync_settings'
  | 'select_script'
  | 'release'
  | 'monitor_on'
export function choosePreload(rows: Preload[], script: string, voice: string, pauses: boolean) {
  const available = rows.filter(
    (x) =>
      x.script_id === script &&
      x.voice_id === voice &&
      x.current_text &&
      x.auto_pauses === pauses &&
      x.status === 'done' &&
      x.segments > 0,
  )
  return available.find((x) => x.speed_percent === 100) ?? available[0]
}
export function roomNumber(input: string) {
  const id = input
    .trim()
    .match(/^(?:https?:\/\/live\.douyin\.com\/)?([a-zA-Z0-9_-]{2,128})\/?(?:\?[^\s]*)?$/)?.[1]
  if (!id) throw Error('请填写抖音直播间 ID 或完整的直播间链接')
  return id
}
export function secondsText(seconds: number) {
  const n = Math.max(0, Math.floor(seconds || 0))
  return [Math.floor(n / 3600), Math.floor(n / 60) % 60, n % 60]
    .map((x) => String(x).padStart(2, '0'))
    .join(':')
}
export function defaults(p: any) {
  const a = p.auxiliary || {}
  return {
    ...p,
    livePlatform: p.livePlatform || 'douyin',
    speechRate: p.speechRate ?? 1,
    appVolume: p.appVolume ?? 65,
    scriptLoop: p.scriptLoop ?? true,
    scriptLoopMode: p.scriptLoopMode || 'single',
    autoSpeechPauses: p.autoSpeechPauses ?? true,
    auxiliary: {
      ...a,
      welcome: { enabled: true, text: '欢迎{昵称}来到直播间！', interval: 30, ...a.welcome },
      follow: { enabled: true, text: '感谢{昵称}的关注！', ...a.follow },
      likes: { enabled: true, text: '谢谢{昵称}的点赞！', ...a.likes },
      questions: {
        enabled: true,
        ...a.questions,
        rules: (a.questions?.rules || []).map((r: any) => ({
          ...r,
          answerDraft: r.answerDraft ?? (r.answers || []).join('\n'),
        })),
      },
    },
  }
}
export function uniqueId() {
  return 'app-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 12)
}
