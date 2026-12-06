import { useEffect, useState } from 'react'
import { apiPost } from '../apiClient.js'

export default function ResultPage({ navigate, result }) {
  const [recommend, setRecommend] = useState(null)

  useEffect(() => {
    if (!result || recommend !== null) return
    let alive = true
    apiPost('/api/recommend', {})
      .then((data) => { if (alive) setRecommend(data) })
      .catch(() => { if (alive) setRecommend({ items: [], degraded: true, message: '推荐加载失败' }) })
    return () => { alive = false }
  }, [result, recommend])

  if (!result) {
    return (
      <section className="page result-page">
        <h2>为你推荐</h2>
        <p>还没有可推荐的内容，请先浏览首页。</p>
        <button type="button" className="btn" onClick={() => navigate('home')}>返回首页</button>
        <footer className="page-footer">慢一点也没关系，光会等你。</footer>
      </section>
    )
  }

  if (result.analysis?.crisis || recommend?.crisis) {
    return (
      <section className="page result-page">
        <h2>给你的建议</h2>
        <div className="crisis-box">{result.analysis?.help_message || recommend?.help_message}</div>
        <button type="button" className="btn" onClick={() => navigate('home')}>返回首页</button>
        <footer className="page-footer">慢一点也没关系，光会等你。</footer>
      </section>
    )
  }

  const encouragements = result.encouragements || []

  return (
    <section className="page result-page">
      <div className="blessing encouragement-box">
        <div className="tag">今日一句</div>
        {encouragements.map((line, i) => <p key={i}>{line}</p>)}
      </div>

      <div className="sec"><h2>为 你 推 荐</h2></div>
      {recommend === null && <p className="hint">推荐加载中…</p>}
      {recommend?.degraded && recommend?.message && <p className="degraded">{recommend.message}</p>}
      {recommend?.items?.map((item, i) => {
        const candidates = item.answer.candidates || []
        const answers = candidates.length > 0
          ? candidates
          : [{ summary: item.answer.summary, url: item.answer.url }]
        return (
          <article key={i} className="card recommend-card">
            <div className={`cover ${i % 2 === 0 ? 'c1' : 'c2'}`} />
            <div className="card-body">
              <h4>{item.question.title}</h4>
              {answers.map((answer, j) => (
                <div key={j} className="candidate">
                  <p className="answer-text">{answer.summary}</p>
                  {answer.url && (
                    <a className="answer-link" href={answer.url} target="_blank" rel="noreferrer">查看知乎回答</a>
                  )}
                </div>
              ))}
              {candidates.length > 0 && <p className="hint">来自知乎的真实回答</p>}
            </div>
          </article>
        )
      })}

      <button type="button" className="btn" onClick={() => navigate('home')}>返回首页</button>
      <footer className="page-footer">慢一点也没关系，光会等你。</footer>
    </section>
  )
}
