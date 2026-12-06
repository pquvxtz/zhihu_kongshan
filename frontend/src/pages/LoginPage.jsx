import { useState } from 'react'
import { apiGet } from '../apiClient.js'
import { PROJECT_NAME } from '../brand.js'

export default function LoginPage({ notice }) {
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  async function handleLogin() {
    setError('')
    setLoading(true)
    try {
      const { authorize_url } = await apiGet('/api/auth/login')
      if (!authorize_url) throw new Error('授权地址为空')
      window.location.assign(authorize_url)
    } catch (err) {
      setError(err.message || '发起登录失败')
      setLoading(false)
    }
  }

  return (
    <section className="page">
      <h1>{PROJECT_NAME}</h1>
      <p>在浏览知乎内容的过程中，停一下，看看此刻的状态，遇见有人这样走过。</p>
      <button type="button" className="primary" onClick={handleLogin} disabled={loading}>
        {loading ? '正在跳转…' : '知乎登录'}
      </button>
      {(notice || error) && <p className="error" role="alert">{notice || error}</p>}
      <p className="hint">未登录不能使用；授权在知乎完成，凭据不会进入本页面。</p>
    </section>
  )
}
