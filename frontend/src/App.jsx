import { useEffect, useState } from 'react'
import { apiGet } from './apiClient.js'
import { PROJECT_NAME, BRAND_SUBTITLE } from './brand.js'
import LoginPage from './pages/LoginPage.jsx'
import HomePage from './pages/HomePage.jsx'
import ResultPage from './pages/ResultPage.jsx'

const PAGES = {
  login: LoginPage,
  home: HomePage,
  result: ResultPage,
}

export default function App() {
  const [page, setPage] = useState('login')
  const [result, setResult] = useState(null)
  const [checking, setChecking] = useState(true)
  const [notice, setNotice] = useState('')
  const [loggedIn, setLoggedIn] = useState(false)

  useEffect(() => {
    let alive = true
    const params = new URLSearchParams(window.location.search)
    const fromCallback = params.get('login') === 'success'
    apiGet('/api/auth/me')
      .then((data) => {
        if (!alive) return
        const ok = data?.logged_in === true
        setLoggedIn(ok)
        if (fromCallback && ok) {
          setNotice('')
          setPage('home')
        } else if (fromCallback && !ok) {
          setNotice('登录未完成，请重新进行知乎授权登录。')
        }
      })
      .catch((err) => {
        if (!alive) return
        setLoggedIn(false)
        if (fromCallback) setNotice(err?.message || '登录未完成，请重新进行知乎授权登录。')
      })
      .finally(() => {
        if (alive) setChecking(false)
        // 清除 URL 中的 login=success，避免刷新后重复跳转
        if (fromCallback) window.history.replaceState({}, '', window.location.pathname)
      })
    return () => { alive = false }
  }, [])

  const checkAuth = async () => {
    try {
      const data = await apiGet('/api/auth/me')
      const ok = data?.logged_in === true
      setLoggedIn(ok)
      return ok
    } catch (err) {
      setLoggedIn(false)
      setNotice(err?.message || '请先登录知乎账号')
      return false
    }
  }

  const navigate = async (next, data) => {
    if (next === 'home' || next === 'result') {
      const ok = await checkAuth()
      if (!ok) {
        setPage('login')
        return
      }
    }
    if (next === 'login') setNotice('')
    if (next === 'result' && data) setResult(data)
    setPage(next)
  }
  const Current = PAGES[page] || LoginPage
  const themed = page === 'home' || page === 'result'

  if (checking) {
    return <div className="app-shell"><main className="app-main"><section className="page"><p>加载中…</p></section></main></div>
  }

  return (
    <div className={themed ? 'app-shell healing-theme' : 'app-shell'}>
      {themed && (
        <>
          <div className="aura a" />
          <div className="aura b" />
          <div className="aura c" />
          <div className="grain" />
        </>
      )}
      {themed && loggedIn && (
        <header className="app-header">
          <div className="brand">{PROJECT_NAME}<small>{BRAND_SUBTITLE}</small></div>
          <div className="header-actions">
            <span className="header-status">已登录</span>
            <button type="button" className="home" onClick={() => navigate('home')}>首页</button>
          </div>
        </header>
      )}
      <main className="app-main">
        <Current navigate={navigate} result={result} notice={notice} />
      </main>
    </div>
  )
}
