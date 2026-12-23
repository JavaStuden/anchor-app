// H5 only ever talks to its own origin. Native builds use the production API by default.
export let base = ''
// #ifdef APP-PLUS
base = (import.meta.env.VITE_ANCHOR_API || 'https://voice.yourunshi.online').replace(/\/$/, '')
if (!/^https:\/\/[a-zA-Z0-9.-]+(:\d+)?$/.test(base) && base !== 'http://127.0.0.1:8765')
  throw Error('仅允许 HTTPS 服务或本地回环')
// #endif
let session = ''
const SESSION_KEY = 'anchor_account_session'
try {
  const saved = uni.getStorageSync(SESSION_KEY)
  if (typeof saved === 'string' && saved) session = saved
} catch {
  // Storage can be unavailable before the native runtime is ready.
}
export function nativeSession() {
  return session
}
function clearSession() {
  session = ''
  try {
    uni.removeStorageSync(SESSION_KEY)
  } catch {
    // Ignore storage failures. The in-memory session is still cleared.
  }
}
export class ApiError extends Error {
  constructor(
    public status: number,
    msg: string,
  ) {
    super(msg)
  }
}
export function request<T = any>(
  path: string,
  body?: any,
  method: 'GET' | 'POST' | 'DELETE' | 'PUT' = body === undefined ? 'GET' : 'POST',
  key?: string,
): Promise<T> {
  if (!path.startsWith('/api/')) return Promise.reject(Error('请求路径无效'))
  const header: Record<string, string> = { 'Content-Type': 'application/json' }
  if (key) header['X-Receiver-Key'] = key
  // #ifdef APP-PLUS
  if (session) header.Cookie = 'anchor_account=' + session
  // #endif
  return new Promise((resolve, reject) =>
    uni.request({
      url: base + path,
      method,
      header,
      timeout:
        path === '/api/mobile/pulse'
          ? 5500
          : /account\/(video|douyin-anchor)\/(scan|start)/.test(path)
            ? 125000
            : 20000,
      data: body,
      withCredentials: true,
      success(r) {
        const d: any = r.data
        if (r.statusCode < 200 || r.statusCode >= 300) {
          if (r.statusCode === 401) clearSession()
          return reject(
            new ApiError(
              r.statusCode,
              typeof d?.detail === 'string' ? d.detail : `请求失败 (${r.statusCode})`,
            ),
          )
        }
        if (d?.remember_token) {
          session = d.remember_token
          try {
            uni.setStorageSync(SESSION_KEY, session)
          } catch {
            // The current runtime can still use the in-memory token.
          }
        }
        if (path === '/api/account/logout') clearSession()
        resolve(d)
      },
      fail() {
        reject(new ApiError(0, '无法连接服务，请检查网络'))
      },
    }),
  )
}
export function uploadVoice(filePath: string, formData: Record<string, string>) {
  return new Promise<any>((resolve, reject) =>
    uni.uploadFile({
      url: base + '/api/voices',
      filePath,
      name: 'audio',
      formData,
      header: session && base ? { Cookie: 'anchor_account=' + session } : {},
      success(r) {
        try {
          const data = JSON.parse(r.data)
          if (r.statusCode === 201) resolve(data)
          else reject(Error(data.detail || '上传失败'))
        } catch {
          reject(Error('服务器返回异常'))
        }
      },
      fail: () => reject(Error('录音上传失败')),
    }),
  )
}

// The QR and console screenshots are account-bound. Do not put credentials in their URL.
export function getRoomImage(platform: 'video' | 'douyin', qr: boolean): Promise<string> {
  const path =
    platform === 'video'
      ? '/api/account/video/screenshot'
      : '/api/account/douyin-anchor/' + (qr ? 'login-qr' : 'screenshot')
  return new Promise((resolve, reject) =>
    uni.request({
      url: base + path,
      method: 'GET',
      withCredentials: true,
      responseType: 'arraybuffer',
      timeout: 12000,
      header: base && session ? { Cookie: 'anchor_account=' + session } : {},
      success(r) {
        const mime = String(r.header?.['content-type'] || r.header?.['Content-Type'] || '').split(
          ';',
        )[0]
        if (
          r.statusCode !== 200 ||
          !['image/jpeg', 'image/png', 'image/webp'].includes(mime) ||
          !(r.data instanceof ArrayBuffer) ||
          r.data.byteLength > 5000000
        )
          return reject(Error('暂未取得扫码画面，请刷新'))
        resolve('data:' + mime + ';base64,' + uni.arrayBufferToBase64(r.data))
      },
      fail() {
        reject(Error('无法获取扫码画面'))
      },
    }),
  )
}
