import { request, ApiError } from './api'
import type { Action, Receiver, Plan } from './model'

// A browser harness for contract and playback tests. It never claims native background support.
export class BrowserSpeaker {
  private main = new Audio()
  private insert = new Audio()
  private plan?: Plan
  private reply = ''
  private finished = ''
  private failed = ''
  private index = 0
  private segment = 1
  private paused = false
  private serial = 0
  private played = 0
  private last = 0
  private lastOk = Date.now()
  private next?: HTMLAudioElement
  private timer = 0
  private busy = false
  private action = ''
  private script = ''
  private pending: any
  private stopped = false
  constructor(
    private receiver: Receiver,
    private update: (s: any) => void,
    private warn: (s: string) => void,
    private disconnect: () => void,
  ) {
    this.main.onended = () => this.advance()
    this.main.onerror = () => this.warn('主话术读取失败，请结束后重试')
    this.insert.onerror = () => this.endReply(false)
    this.main.preload = 'auto'
  }
  open() {
    void this.tick()
    this.timer = window.setInterval(() => this.tick(), 650)
  }
  send(a: Action, script = '') {
    if (this.action === 'release' || (this.action === 'stop' && a !== 'release')) return
    this.action = a
    this.script = script
    if (a === 'release' || a === 'stop') this.stopAudio()
  }
  close() {
    this.stopped = true
    window.clearInterval(this.timer)
    this.stopAudio()
  }
  private stopAudio() {
    this.sample()
    this.main.pause()
    this.insert.pause()
    this.reply = ''
    this.plan = undefined
    this.next = undefined
    this.last = 0
  }
  private advance() {
    const p = this.plan
    if (!p) return
    if (++this.segment > p.pool[this.index].count) {
      this.segment = 1
      this.index++
    }
    if (this.index >= p.pool.length) {
      if (!p.loop) {
        this.paused = true
        this.index = 0
        this.send('pause')
        this.load()
        return
      }
      this.index = 0
    }
    this.load()
  }
  private load() {
    const p = this.plan
    if (!p) return
    const x = p.pool[this.index],
      src = (n: number) => `/api/live-preloads/${x.id}/segments/${n}`
    this.main.src = src(this.segment)
    this.main.playbackRate = p.speed / x.speed
    this.main.volume = p.volume / 100
    this.next = this.segment < x.count ? new Audio(src(this.segment + 1)) : undefined
    this.resume()
  }
  private resume() {
    if (
      (!this.reply || this.insert.readyState < 2) &&
      !this.paused &&
      this.plan &&
      this.plan.track !== 'monitor' &&
      this.main.paused
    )
      void this.main.play().catch(() => this.warn('浏览器未允许播放，请在发声设备点击继续'))
  }
  private endReply(ok: boolean) {
    if (!this.reply) return
    this.sample()
    if (ok) this.finished = this.reply
    else this.failed = this.reply
    this.reply = ''
    this.insert.pause()
    this.resume()
  }
  private sample() {
    const t = this.insert.currentTime
    if (this.reply && t > this.last)
      this.played += Math.min(2, (t - this.last) / this.insert.playbackRate)
    this.last = t
  }
  private apply(r: any) {
    this.update(r.state)
    if (r.error) this.warn(r.error)
    if (!r.plan) {
      this.stopAudio()
      return
    }
    const p: Plan = r.plan,
      changed = p.track !== this.plan?.track
    this.plan = p
    this.paused = r.paused
    if (changed || !p.pool[this.index]) {
      this.index = 0
      this.segment = 1
      if (p.track !== 'monitor') this.load()
      else this.main.pause()
    }
    this.main.volume = this.insert.volume = p.volume / 100
    this.main.playbackRate = p.speed / (p.pool[this.index]?.speed || 100)
    const x = r.reply
    if (this.reply && this.reply !== x?.id) {
      this.sample()
      this.reply = ''
      this.insert.pause()
    }
    if (r.paused) this.main.pause()
    else this.resume()
    if (x && !this.reply && this.finished !== x.id && this.failed !== x.id) {
      this.reply = x.id
      let part = 1
      const start = () => {
        this.last = 0
        this.insert.src = `/api/jobs/${x.id}/segments/${x.voice}/${part}`
        this.insert.playbackRate = p.speed / 100
        this.insert.oncanplay = () => {
          if (this.reply !== x.id) return
          this.insert.oncanplay = null
          this.main.pause()
          void this.insert.play().catch(() => this.endReply(false))
        }
      }
      this.insert.onended = () => {
        this.sample()
        if (part++ < x.count) start()
        else this.endReply(true)
      }
      start()
    }
  }
  private async tick() {
    if (this.stopped) return
    if (Date.now() - this.lastOk >= 19000) {
      this.disconnect()
      this.warn('连接超时，已停止出声，请重新连接')
      return
    }
    if (this.busy) return
    this.busy = true
    this.sample()
    if (!this.pending) {
      this.pending = {
        receiver: this.receiver.id,
        platform: this.receiver.platform,
        serial: ++this.serial,
        action: this.action,
        script: this.script,
        track: this.plan?.track || '',
        position: Math.round(this.main.currentTime * 1000),
        played: this.played,
        finished: this.finished,
        failed: this.failed,
        audible:
          (!this.main.paused && this.main.readyState >= 2) ||
          (!this.insert.paused && this.insert.readyState >= 2),
      }
      this.action = ''
      this.script = ''
    }
    try {
      const r = await request('/api/mobile/pulse', this.pending, 'POST', this.receiver.key)
      if (this.stopped) return
      this.lastOk = Date.now()
      const old = this.pending
      this.pending = undefined
      if (old.action === 'release') {
        this.disconnect()
        return
      }
      if (this.action !== 'release' && this.action !== 'stop') this.apply(r)
    } catch (e) {
      if (e instanceof ApiError && [401, 402, 403, 409, 422].includes(e.status)) {
        this.disconnect()
        this.warn(e.message)
      }
    } finally {
      this.busy = false
    }
  }
}
