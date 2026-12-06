// 统一 fetch 封装：同源 /api 请求，携带会话 cookie，统一错误解析。
// 前端不接触任何凭据（Access Secret / OAuth Token / Cookie）。
export async function apiGet(path) {
  return request(path, { method: 'GET' })
}

export async function apiPost(path, body) {
  return request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body ?? {}),
  })
}

async function request(path, options) {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), 60000)
  let res
  try {
    res = await fetch(path, { credentials: 'include', ...options, signal: controller.signal })
  } catch (err) {
    if (err?.name === 'AbortError') throw new Error('请求超时，请稍后重试')
    throw new Error('网络异常，请稍后重试')
  } finally {
    clearTimeout(timeout)
  }

  let payload = null
  try {
    payload = await res.json()
  } catch {
    // 非 JSON 响应按状态码处理
  }

  if (!res.ok) {
    const message = payload?.error || payload?.message || `请求失败（${res.status}）`
    const error = new Error(message)
    error.status = res.status
    throw error
  }
  return payload
}
