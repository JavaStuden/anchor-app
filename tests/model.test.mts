import test from 'node:test'
import assert from 'node:assert/strict'
import { choosePreload, roomNumber, secondsText, defaults, uniqueId } from '../src/services/model.ts'
test('只选择当前版本、声音和停顿配置相符的已完成音频', () => {
  const sample = {
    script_id: 's',
    voice_id: 'v',
    speed_percent: 110,
    auto_pauses: false,
    current_text: true,
    status: 'done',
    segments: 3,
  }
  const bad = [
    { ...sample, status: 'running' },
    { ...sample, current_text: false },
    { ...sample, segments: 0 },
    { ...sample, voice_id: 'old' },
  ]
  assert.equal(choosePreload(bad, 's', 'v', false), undefined)
  assert.equal(
    choosePreload([...bad, sample, { ...sample, speed_percent: 100 }], 's', 'v', false)?.speed_percent,
    100,
  )
})
test('直播间只接受房间编号或抖音直播链接', () => {
  assert.equal(roomNumber('https://live.douyin.com/10086?x=y'), '10086')
  assert.throws(() => roomNumber('https://other.test/10086'))
})
test('可保留零音量和已关闭的互动配置', () => {
  const p = defaults({ appVolume: 0, auxiliary: { welcome: { enabled: false } } })
  assert.equal(p.appVolume, 0)
  assert.equal(p.auxiliary.welcome.enabled, false)
  assert.equal(secondsText(3661.5), '01:01:01')
  assert.notEqual(uniqueId(), uniqueId())
})
