import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.jsx'
import { PROJECT_NAME } from './brand.js'
import './styles.css'

document.title = PROJECT_NAME

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
