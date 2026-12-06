import { useEffect, useState } from 'react'
import { apiGet, apiPost } from '../apiClient.js'

const KEY_LABELS = ['A', 'B', 'C', 'D']

function HotCard({ item }) {
  return (
    <article className="card hot-card">
      <span className="rank">{item.rank}</span>
      {item.url ? (
        <a href={item.url} target="_blank" rel="noreferrer">{item.title}</a>
      ) : (
        <span className="placeholder-title">{item.title}</span>
      )}
      {item.summary && <p className="summary">{item.summary}</p>}
    </article>
  )
}

function QuestionCard({ question, answer, onAnswer }) {
  const isImage = question.type === 'image'
  return (
    <article className="card question-card">
      <h3>{question.prompt}</h3>
      <div className={isImage ? 'image-options' : 'text-options'}>
        {question.options.map((opt, i) => {
          const key = opt.key || KEY_LABELS[i]
          const selected = answer === key
          return (
            <button
              key={question.id + key}
              type="button"
              className={`option ${selected ? 'selected' : ''}`}
              onClick={() => onAnswer(question.id, key)}
            >
              {isImage ? (
                <>
                  <img src={opt.image} alt={`${key} 选项`} loading="lazy" decoding="async" />
                  <span className="option-key">{key}</span>
                </>
              ) : (
                <><span className="option-key">{key}</span> {opt.label}</>
              )}
            </button>
          )
        })}
      </div>
    </article>
  )
}

export default function HomePage({ navigate }) {
  const [items, setItems] = useState([])
  const [answers, setAnswers] = useState({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [meta, setMeta] = useState({})

  useEffect(() => {
    let alive = true
    apiGet('/api/home')
      .then((data) => {
        if (!alive) return
        setItems(data.items || [])
        setMeta({ degraded: data.degraded, message: data.message })
      })
      .catch((err) => {
        if (alive) setError(err.message || '首页加载失败')
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => { alive = false }
  }, [])

  function handleAnswer(id, key) {
    setAnswers((prev) => ({ ...prev, [id]: key }))
  }

  async function handleSubmit() {
    setError('')
    try {
      const result = await apiPost('/api/submit', { answers })
      navigate('result', result)
    } catch (err) {
      setError(err.message || '提交失败')
    }
  }

  if (loading) return <section className="page"><p>加载中…</p></section>
  if (error) return <section className="page"><p className="error">{error}</p></section>

  return (
    <section className="page home-page">
      {meta.degraded && <p className="degraded">{meta.message}</p>}
      <div className="feed">
        {items.map((item, i) => item.kind === 'hot' ? (
          <HotCard key={`hot-${item.rank}-${i}`} item={item} />
        ) : (
          <QuestionCard
            key={`q-${item.question.id}`}
            question={item.question}
            answer={answers[item.question.id]}
            onAnswer={handleAnswer}
          />
        ))}
      </div>
      <button type="button" className="primary submit btn" onClick={handleSubmit}>
        个性化推荐
      </button>
    </section>
  )
}
