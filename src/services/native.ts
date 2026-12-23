import { base, nativeSession } from './api'
import type { Action, Receiver } from './model'
import { openSpeaker, sendSpeaker, speakerSnapshot, closeSpeaker } from '@/uni_modules/anchor-audio'
export class NativeSpeaker {
  private timer?: ReturnType<typeof setInterval>
  private last = ''
  constructor(
    private receiver: Receiver,
    private update: (s: any) => void,
    private warn: (s: string) => void,
    private disconnect: () => void,
  ) {}
  open() {
    const token = nativeSession()
    if (!token || !this.receiver.key) throw Error('请重新登录后连接发声端')
    openSpeaker(
      JSON.stringify({
        base,
        token,
        receiver: this.receiver.id,
        key: this.receiver.key,
        platform: this.receiver.platform,
      }),
    )
    this.timer = setInterval(() => {
      const raw = speakerSnapshot()
      if (raw === this.last) return
      this.last = raw
      const r = JSON.parse(raw || '{}')
      if (r.state) this.update(r.state)
      if (r.closed) this.disconnect()
      if (r.error) this.warn(r.error)
    }, 500)
  }
  send(action: Action, script = '') {
    sendSpeaker(action, script)
  }
  close() {
    clearInterval(this.timer)
    closeSpeaker()
  }
}
