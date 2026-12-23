import { FormEvent, useEffect, useState } from 'react'

// Debug hook
function useDebugConfirmModal(confirmModal: any) {
  useEffect(() => {
    console.log('USE EFFECT: confirmModal changed to', confirmModal)
  }, [confirmModal])
}
import './style.css'
import './p0.css'

type Bot = {
  id: number
  name: string
  business_name: string
  description: string
  instructions: string
  welcome_message: string
  color: string
  allowed_domains: string[]
  document_count: number
  is_active: boolean
  is_published: boolean
}

type Message = { role: string; content: string }
type DocumentItem = {
  id: number
  name: string
  size_chars: number
  created_at: string
  indexing_status?: string
  index_job?: {
    id: number
    status: string
    attempts: number
    last_error: string | null
  } | null
}

type ConversationItem = {
  id: number
  visitor_id: string
  created_at: string
  message_count: number
  last_message?: {
    id: number
    role: string
    content: string
    created_at: string
  }
}

type ConversationDetail = {
  id: number
  visitor_id: string
  created_at: string
  messages: Array<{
    id: number
    role: string
    content: string
    created_at: string
  }>
  next_cursor: number | null
}

type ConversationListResponse = {
  conversations: ConversationItem[]
  next_cursor: number | null
}

type SourceReference = {
  document_id: number
  document_name: string
  excerpt: string
}

type PlaygroundChatOut = {
  answer: string
  sources: SourceReference[]
  retrieval_mode: 'hybrid' | 'lexical' | 'fallback'
  provider_status: 'available' | 'fallback'
}

type PublishingStatus = {
  is_published: boolean
  is_active: boolean
  published_at: string | null
  embed_snippet: string
  public_url: string | null
}

type BotPublishResponse = {
  message: string
  published_at: string
  is_published: boolean
}

type BotUnpublishResponse = {
  message: string
  is_published: boolean
}

const API = import.meta.env.VITE_API_URL ?? ''

class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

function errorMessage(error: unknown) {
  if (error instanceof TypeError) {
    return 'Não foi possível conectar à API. Verifique se o servidor está ativo e tente novamente.'
  }
  return error instanceof Error ? error.message : 'Ocorreu um erro inesperado.'
}

function responseError(data: { detail?: unknown }, fallback: string) {
  if (typeof data.detail === 'string') return data.detail
  if (Array.isArray(data.detail)) {
    return data.detail
      .map((item) => (item && typeof item === 'object' && 'msg' in item ? String(item.msg) : ''))
      .filter(Boolean)
      .join(' ')
  }
  return fallback
}

async function request(path: string, init: RequestInit = {}) {
  const response = await fetch(`${API}${path}`, {
    ...init,
    credentials: 'include',
    headers: {
      ...(init.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...init.headers,
    },
  })

  if (!response.ok) {
    const result = await response.json().catch(() => ({}))
    throw new ApiError(
      responseError(result, 'Não foi possível concluir a operação.'),
      response.status,
    )
  }

  return response.status === 204 ? null : response.json()
}

export default function App() {
  console.log('App component function called')
  const [authenticated, setAuthenticated] = useState(false)
  const [sessionChecked, setSessionChecked] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [register, setRegister] = useState(false)
  const [bots, setBots] = useState<Bot[]>([])
  const [selected, setSelected] = useState<Bot | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [question, setQuestion] = useState('')
  const [conversation, setConversation] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [sources, setSources] = useState<SourceReference[]>([])
  const [retrievalMode, setRetrievalMode] = useState<'hybrid' | 'lexical' | 'fallback' | ''>('')
  const [providerStatus, setProviderStatus] = useState<'available' | 'fallback' | ''>('')
  const [loading, setLoading] = useState(false)
  const [tab, setTab] = useState('overview')
  const [isCreateOpen, setIsCreateOpen] = useState(false)
  const [newBotName, setNewBotName] = useState('')
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved'>('idle')
  const [documents, setDocuments] = useState<DocumentItem[]>([])
  const [documentsLoading, setDocumentsLoading] = useState(false)
  const [uploading, setUploading] = useState(false)

  // Publishing state
  const [publishingStatus, setPublishingStatus] = useState<PublishingStatus | null>(null)
  const [publishingLoading, setPublishingLoading] = useState(false)
  const [publishingError, setPublishingError] = useState('')
  const [copiedSnippet, setCopiedSnippet] = useState(false)

  // Conversation History state
  const [conversations, setConversations] = useState<ConversationItem[]>([])
  const [conversationsLoading, setConversationsLoading] = useState(false)
  const [conversationsError, setConversationsError] = useState('')
  const [conversationsNextCursor, setConversationsNextCursor] = useState<number | null>(null)
  const [selectedConversation, setSelectedConversation] = useState<ConversationDetail | null>(null)
  const [conversationMessagesLoading, setConversationMessagesLoading] = useState(false)
  const [conversationMessagesError, setConversationMessagesError] = useState('')
  const [conversationMessagesNextCursor, setConversationMessagesNextCursor] = useState<number | null>(null)
  const [showDeleteConfirm, setShowDeleteConfirm] = useState<number | null>(null)
  const [confirmModal, setConfirmModal] = useState<{ title: string; message: string; onConfirm: () => void; variant?: 'danger' | 'primary' } | null>(null)

  useDebugConfirmModal(confirmModal)

  const showConfirm = (title: string, message: string, onConfirm: () => void, variant: 'danger' | 'primary' = 'danger') => {
    setConfirmModal({ title, message, onConfirm, variant })
  }

  const closeConfirm = () => {
    setConfirmModal(null)
  }

  const loadDocuments = async (botId: number) => {
    setDocumentsLoading(true)
    try {
      setDocuments(await request(`/api/bots/${botId}/documents`))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setDocumentsLoading(false)
    }
  }

  const refresh = async () => {
    setLoading(true)
    try {
      const data = await request('/api/bots')
      setBots(data)
      if (selected) {
        setSelected(data.find((bot: Bot) => bot.id === selected.id) || null)
      }
    } finally {
      setLoading(false)
    }
  }

  const fetchPublishingStatus = async (botId: number) => {
    setPublishingLoading(true)
    setPublishingError('')
    try {
      const status = await request(`/api/bots/${botId}/publishing`)
      setPublishingStatus(status)
    } catch (e) {
      setPublishingError(errorMessage(e))
      setPublishingStatus(null)
    } finally {
      setPublishingLoading(false)
    }
  }

  const fetchConversations = async (botId: number, cursor?: number) => {
    setConversationsLoading(true)
    setConversationsError('')
    try {
      const params = new URLSearchParams()
      params.set('limit', '20')
      if (cursor) params.set('before_id', String(cursor))
      const response: ConversationListResponse = await request(`/api/bots/${botId}/conversations?${params.toString()}`)
      if (cursor) {
        setConversations((prev) => [...prev, ...response.conversations])
      } else {
        setConversations(response.conversations)
      }
      setConversationsNextCursor(response.next_cursor)
    } catch (e) {
      setConversationsError(errorMessage(e))
    } finally {
      setConversationsLoading(false)
    }
  }

  const fetchConversationMessages = async (botId: number, conversationId: number, cursor?: number) => {
    setConversationMessagesLoading(true)
    setConversationMessagesError('')
    try {
      const params = new URLSearchParams()
      params.set('limit', '50')
      if (cursor) params.set('before_id', String(cursor))
      const response: ConversationDetail = await request(`/api/bots/${botId}/conversations/${conversationId}/messages?${params.toString()}`)
      if (cursor) {
        setSelectedConversation((prev) => prev ? {
          ...prev,
          messages: [...prev.messages, ...response.messages],
          next_cursor: response.next_cursor
        } : response)
      } else {
        setSelectedConversation(response)
      }
      setConversationMessagesNextCursor(response.next_cursor)
    } catch (e) {
      setConversationMessagesError(errorMessage(e))
    } finally {
      setConversationMessagesLoading(false)
    }
  }

  const deleteConversation = async (botId: number, conversationId: number) => {
    setShowDeleteConfirm(null)
    try {
      await request(`/api/bots/${botId}/conversations/${conversationId}`, { method: 'DELETE' })
      // Remove from local list
      setConversations((prev) => prev.filter((c) => c.id !== conversationId))
      // Clear selected if it was the deleted one
      if (selectedConversation?.id === conversationId) {
        setSelectedConversation(null)
      }
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const loadMoreConversations = () => {
    if (conversationsNextCursor && !conversationsLoading) {
      fetchConversations(selected!.id, conversationsNextCursor)
    }
  }

  const loadMoreConversationMessages = () => {
    if (selectedConversation && conversationMessagesNextCursor && !conversationMessagesLoading) {
      fetchConversationMessages(selected!.id, selectedConversation.id, conversationMessagesNextCursor)
    }
  }

  const openConversation = (conversationId: number) => {
    const conversation = conversations.find((c) => c.id === conversationId)
    if (conversation) {
      setSelectedConversation(null)
      fetchConversationMessages(selected!.id, conversationId)
    }
  }

  const publishBot = async (botId: number) => {
    setPublishingLoading(true)
    setPublishingError('')
    try {
      const result = await request(`/api/bots/${botId}/publish`, { method: 'POST' })
      setPublishingStatus((prev) => prev ? { ...prev, ...result } : null)
      // Refresh to get updated embed snippet
      await fetchPublishingStatus(botId)
      // Also refresh the bot list to update is_published status
      await refresh()
      return true
    } catch (e) {
      setPublishingError(errorMessage(e))
      return false
    } finally {
      setPublishingLoading(false)
    }
  }

  const unpublishBot = async (botId: number) => {
    setPublishingLoading(true)
    setPublishingError('')
    try {
      const result = await request(`/api/bots/${botId}/unpublish`, { method: 'POST' })
      setPublishingStatus((prev) => prev ? { ...prev, ...result } : null)
      // Refresh to get updated embed snippet
      await fetchPublishingStatus(botId)
      // Also refresh the bot list to update is_published status
      await refresh()
      return true
    } catch (e) {
      setPublishingError(errorMessage(e))
      return false
    } finally {
      setPublishingLoading(false)
    }
  }

  const copyEmbedSnippet = async () => {
    if (!publishingStatus?.embed_snippet) return
    try {
      await navigator.clipboard.writeText(publishingStatus.embed_snippet)
      setCopiedSnippet(true)
      window.setTimeout(() => setCopiedSnippet(false), 2000)
    } catch {
      // Fallback for browsers without clipboard API
      const textarea = document.createElement('textarea')
      textarea.value = publishingStatus.embed_snippet
      document.body.appendChild(textarea)
      textarea.select()
      document.execCommand('copy')
      document.body.removeChild(textarea)
      setCopiedSnippet(true)
      window.setTimeout(() => setCopiedSnippet(false), 2000)
    }
  }

  const logout = () => {
    void fetch(`${API}/api/auth/logout`, {
      method: 'POST',
      credentials: 'include',
    }).catch(() => undefined)
    setAuthenticated(false)
    setSessionChecked(true)
    setEmail('')
    setPassword('')
    setBots([])
    setSelected(null)
    setMessages([])
    setConversation(null)
    setError('')
  }

  useEffect(() => {
    request('/api/auth/me')
      .then((user: { email: string }) => {
        setEmail(user.email)
        setAuthenticated(true)
      })
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 401) setAuthenticated(false)
        else setError('Não foi possível verificar sua sessão.')
      })
      .finally(() => setSessionChecked(true))
  }, [])

  useEffect(() => {
    if (authenticated) {
      refresh().catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 401) logout()
        else setError('Não foi possível carregar seus assistentes. Verifique a conexão com a API e tente novamente.')
      })
    }
  }, [authenticated])

  useEffect(() => {
    if (selected && tab === 'knowledge') {
      void loadDocuments(selected.id)
    }
  }, [selected?.id, tab])

  const auth = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')

    try {
      const data = await fetch(`${API}/api/auth/${register ? 'register' : 'login'}`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      })
      const result = await data.json().catch(() => ({}))

      if (!data.ok) {
        throw new ApiError(responseError(result, 'Falha ao entrar.'), data.status)
      }

      setEmail(result.user.email)
      setAuthenticated(true)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const openBot = (bot: Bot) => {
    setSelected(bot)
    setTab('overview')
    setMessages([])
    setConversation(null)
    setDocuments([])
    setPublishingStatus(null)
    setPublishingError('')
    void loadDocuments(bot.id)
    void fetchPublishingStatus(bot.id)
  }

  const createBot = async () => {
    const name = newBotName.trim()
    if (!name) return

    try {
      const bot = await request('/api/bots', {
        method: 'POST',
        body: JSON.stringify({ name, business_name: '', description: '' }),
      })

      setBots((current) => [bot, ...current])
      setIsCreateOpen(false)
      setNewBotName('')
      openBot(bot)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const update = async (changes: Partial<Bot>) => {
    if (!selected) return

    setSaveState('saving')

    try {
      const updated = await request(`/api/bots/${selected.id}`, {
        method: 'PATCH',
        body: JSON.stringify(changes),
      })

      setSelected(updated)
      setBots((current) => current.map((bot) => (bot.id === updated.id ? updated : bot)))
      setSaveState('saved')
      window.setTimeout(() => setSaveState('idle'), 1400)
    } catch (e) {
      setError(errorMessage(e))
      setSaveState('idle')
    }
  }

  const remove = async (bot: Bot) => {
    showConfirm(
      'Excluir assistente',
      `Excluir “${bot.name}” e todos os seus dados?`,
      async () => {
        try {
          await request(`/api/bots/${bot.id}`, { method: 'DELETE' })
          setBots((current) => current.filter((item) => item.id !== bot.id))
          if (selected?.id === bot.id) setSelected(null)
        } catch (e) {
          setError(errorMessage(e))
        }
      }
    )
  }

  const exportAccount = async () => {
    try {
      const data = await request('/api/account/export')
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `flowforge-dados-${new Date().toISOString().slice(0, 10)}.json`
      link.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const removeAccount = async () => {
    showConfirm(
      'Excluir conta',
      'Excluir sua conta e todos os assistentes, documentos e conversas? Esta ação não pode ser desfeita.',
      async () => {
        try {
          await request('/api/account', { method: 'DELETE' })
          logout()
        } catch (e) {
          setError(errorMessage(e))
        }
      }
    )
  }

  const send = async (event: FormEvent) => {
    event.preventDefault()
    if (!selected || !question.trim()) return

    const text = question.trim()
    setQuestion('')
    setMessages((current) => [...current, { role: 'user', content: text }])
    setBusy(true)
    setError('')
    setSources([])
    setRetrievalMode('')
    setProviderStatus('')

    try {
      // Build conversation history from messages (excluding the last user message we just added)
      const history = messages.slice(-6).map((msg) => ({
        role: msg.role,
        content: msg.content,
      }))

      const response = await fetch(`${API}/api/bots/${selected.id}/playground/chat`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, conversation_history: history }),
      })
      const data = await response.json()

      if (!response.ok) {
        const detail = data?.detail
        throw new Error(typeof detail === 'string' ? detail : 'Falha ao responder')
      }

      const result: PlaygroundChatOut = data

      if (!result.answer) {
        throw new Error('Falha ao responder')
      }

      setMessages((current) => [...current, { role: 'assistant', content: result.answer }])
      setSources(result.sources || [])
      setRetrievalMode(result.retrieval_mode || '')
      setProviderStatus(result.provider_status || '')
    } catch (e) {
      setError(errorMessage(e))
      // Remove the assistant message placeholder on error
      setMessages((current) => current.slice(0, -1))
    } finally {
      setBusy(false)
    }
  }

  const upload = async (file?: File) => {
    if (!file || !selected) return

    const allowedExtensions = ['pdf', 'txt', 'md', 'csv']
    const extension = file.name.split('.').pop()?.toLowerCase()
    if (!extension || !allowedExtensions.includes(extension)) {
      setError('Formato não suportado. Envie PDF, TXT, MD ou CSV.')
      return
    }
    if (file.size > 5 * 1024 * 1024) {
      setError('O arquivo excede o limite de 5 MB.')
      return
    }

    const form = new FormData()
    form.append('file', file)
    setUploading(true)

    try {
      await request(`/api/bots/${selected.id}/documents`, { method: 'POST', body: form })
      await refresh()
      await loadDocuments(selected.id)
      setError('')
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setUploading(false)
    }
  }

  const removeDocument = async (document: DocumentItem) => {
    console.log('removeDocument called, selected:', selected)
    if (!selected) return
    console.log('showConfirm being called')
    showConfirm(
      'Excluir documento',
      `Excluir o documento “${document.name}”?`,
      async () => {
        try {
          await request(`/api/bots/${selected.id}/documents/${document.id}`, { method: 'DELETE' })
          await refresh()
          await loadDocuments(selected.id)
        } catch (e) {
          setError(errorMessage(e))
        }
      }
    )
  }

  const reindexDocument = async (document: DocumentItem) => {
    if (!selected) return
    try {
      await request(`/api/bots/${selected.id}/documents/${document.id}/reindex`, { method: 'POST' })
      await loadDocuments(selected.id)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const retryDocument = async (document: DocumentItem) => {
    if (!selected) return
    try {
      await request(`/api/bots/${selected.id}/documents/${document.id}/retry`, { method: 'POST' })
      await loadDocuments(selected.id)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const totalDocuments = bots.reduce((sum, bot) => sum + bot.document_count, 0)

  if (!sessionChecked) {
    return (
      <main className="auth-page">
        <p className="muted">Verificando sua sessão…</p>
      </main>
    )
  }

  if (!authenticated) {
    return (
      <main className="auth-page">
        <div className="auth-card">
          <div className="brand">
            <span className="brand-icon">✳</span>
            <span>FlowForge</span>
          </div>

          <p className="eyebrow">SUA IDEIA. SUA INTELIGÊNCIA.</p>
          <h1>{register ? 'Crie sua conta' : 'Bem-vindo de volta'}</h1>
          <p className="muted">Crie assistentes inteligentes para o seu negócio — sem escrever código.</p>

          <form onSubmit={auth}>
            <label>
              E-mail
              <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="voce@empresa.com" />
            </label>

            <label>
              Senha
              <input type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Mínimo de 8 caracteres" />
            </label>

            {error && <p className="error">{error}</p>}

            <button className="primary full" disabled={busy}>
              {busy ? 'Aguarde…' : register ? 'Criar conta' : 'Entrar'}
            </button>
          </form>

          <p className="switch">
            {register ? 'Já tem uma conta?' : 'Ainda não tem uma conta?'}
            <button type="button" onClick={() => { setRegister(!register); setError('') }}>
              {register ? 'Entrar' : 'Cadastre-se'}
            </button>
          </p>
        </div>
      </main>
    )
  }

  
  return (
    <div className="layout">
      {isCreateOpen && (
        <div className="modal-backdrop" onClick={() => setIsCreateOpen(false)}>
          <div className="modal" onClick={(event) => event.stopPropagation()}>
            <div className="modal-header">
              <div>
                <p className="eyebrow">NOVO ASSISTENTE</p>
                <h3>Crie seu chatbot</h3>
              </div>
              <button className="icon-button" type="button" onClick={() => setIsCreateOpen(false)} aria-label="Fechar">×</button>
            </div>

            <label>
              Nome do assistente
              <input
                value={newBotName}
                onChange={(e) => setNewBotName(e.target.value)}
                placeholder="Ex.: Vendedora de salão"
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    createBot()
                  }
                }}
              />
            </label>

            <div className="modal-actions">
              <button className="secondary" type="button" onClick={() => setIsCreateOpen(false)}>
                Cancelar
              </button>
              <button className="primary" type="button" disabled={!newBotName.trim()} onClick={createBot}>
                Criar assistente
              </button>
            </div>
          </div>
        </div>
      )}

      <aside className="sidebar">
        <div className="brand">
          <span className="brand-icon">✳</span>
          <span>FlowForge</span>
        </div>

        <div className="workspace">
          <div className="workspace-icon">F</div>
          <div>
            <strong>Meu espaço</strong>
            <small>Plano gratuito</small>
          </div>
          <span className="chevron">⌄</span>
        </div>

        <p className="nav-label">ESPAÇO DE TRABALHO</p>
        <button className={!selected ? 'nav-item active' : 'nav-item'} onClick={() => setSelected(null)}>
          ▦ <span>Visão geral</span>
        </button>

        <div className="bot-heading">
          <p className="nav-label">SEUS ASSISTENTES</p>
          <button aria-label="Criar assistente" onClick={() => setIsCreateOpen(true)}>＋</button>
        </div>

        {bots.map((bot) => (
          <button
            key={bot.id}
            className={selected?.id === bot.id ? 'nav-item active' : 'nav-item'}
            onClick={() => openBot(bot)}
          >
            <span className="bot-dot" style={{ background: bot.color }} />
            {bot.name}
          </button>
        ))}

        <button className="nav-item create-link" onClick={() => setIsCreateOpen(true)}>
          ＋ <span>Criar assistente</span>
        </button>

        <div className="sidebar-bottom">
          <div className="usage">
            <div className="usage-row">
              <span>Mensagens este mês</span>
              <strong>—</strong>
            </div>
            <div className="progress"><i /></div>
            <small>Os limites serão habilitados em breve.</small>
          </div>

          <button
            className="profile"
            onClick={logout}
          >
            <span className="avatar">{email?.[0]?.toUpperCase() || 'U'}</span>
            <span>
              <strong>{email || 'Sua conta'}</strong>
              <small>Sair da conta</small>
            </span>
            <span className="chevron">↗</span>
          </button>
          <div className="account-actions">
            <button type="button" className="secondary" onClick={exportAccount}>
              Exportar dados
            </button>
            <button type="button" className="danger" onClick={removeAccount}>
              Excluir conta
            </button>
          </div>
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div>
            <span className="crumb">Workspace</span>
            <span className="crumb-sep">/</span>
            <strong>{selected?.name || 'Visão geral'}</strong>
          </div>
          <span className="status"><i /> Todos os sistemas operacionais</span>
        </header>

        {error && (
          <div className="toast" onClick={() => setError('')}>
            {error}
            <button type="button">×</button>
          </div>
        )}

        {!selected ? (
          <section className="content">
            <div className="welcome">
              <div>
                <p className="eyebrow">SEU NEGÓCIO MERECE MAIS TEMPO</p>
                <h1>Bom trabalho. Vamos automatizar?</h1>
                <p className="muted">Seus assistentes cuidam das perguntas repetitivas para você focar no que importa.</p>
              </div>
              <button className="primary" onClick={() => setIsCreateOpen(true)}>＋ Criar assistente</button>
            </div>

            <div className="stats">
              <article>
                <span className="stat-icon purple">✳</span>
                <p>Assistentes ativos</p>
                <strong>{bots.length}</strong>
                <small>Seu espaço de trabalho</small>
              </article>
              <article>
                <span className="stat-icon blue">◷</span>
                <p>Conversas</p>
                <strong>—</strong>
                <small>Histórico disponível por assistente</small>
              </article>
              <article>
                <span className="stat-icon green">↗</span>
                <p>Documentos</p>
                <strong>{totalDocuments}</strong>
                <small>Na sua base de conhecimento</small>
              </article>
            </div>

            {bots.length ? (
              <div className="section-title">
                <div>
                  <h2>Seus assistentes</h2>
                  <p className="muted">Gerencie e teste seus chatbots.</p>
                </div>
                <button className="secondary" onClick={() => setIsCreateOpen(true)}>＋ Novo assistente</button>
              </div>
            ) : (
              <div className="empty">
                <div className="empty-icon">✳</div>
                <h2>Seu primeiro assistente começa aqui</h2>
                <p>Conte o que seu negócio faz, adicione informações importantes e teste seu assistente em minutos.</p>
                <button className="primary" onClick={() => setIsCreateOpen(true)}>Criar meu primeiro assistente</button>
              </div>
            )}

            <div className="bot-grid">
              {bots.map((bot) => (
                <article className="bot-card" key={bot.id} onClick={() => openBot(bot)}>
                  <div className="bot-card-icon" style={{ background: `${bot.color}18`, color: bot.color }}>✳</div>
                  <button
                    className="more"
                    aria-label="Excluir"
                    onClick={(event) => {
                      event.stopPropagation()
                      remove(bot)
                    }}
                  >
                    •••
                  </button>
                  <h3>{bot.name}</h3>
                  <p>{bot.business_name || bot.description || 'Adicione informações sobre seu negócio'}</p>
                  <div className="card-footer">
                    <span>▤ {bot.document_count} documentos</span>
                    <span className="open-arrow">↗</span>
                  </div>
                </article>
              ))}
            </div>
          </section>
        ) : (
          <section className="content bot-content">
            <div className="bot-title">
              <div className="bot-card-icon large" style={{ background: `${selected.color}18`, color: selected.color }}>✳</div>
              <div>
                <div className="eyebrow">ASSISTENTE</div>
                <h1>{selected.name}</h1>
                <p className="muted">Configure, ensine e teste seu chatbot.</p>
              </div>

              <div className="inline-actions">
                <div className={`save-pill ${saveState !== 'idle' ? saveState : ''}`}>
                  {saveState === 'saving' ? 'Salvando…' : saveState === 'saved' ? 'Salvo' : 'Pronto'}
                </div>
                <button className="danger" onClick={() => remove(selected)}>Excluir</button>
              </div>
            </div>

            <nav className="tabs" role="tablist" aria-label="Abas do chatbot">
            <button role="tab" className={tab === 'overview' ? 'tab active-tab' : 'tab'} onClick={() => setTab('overview')} aria-selected={tab === 'overview'}>Configuração</button>
            <button role="tab" className={tab === 'knowledge' ? 'tab active-tab' : 'tab'} onClick={() => setTab('knowledge')} aria-selected={tab === 'knowledge'}>Base de conhecimento <span className="count">{selected.document_count}</span></button>
            <button role="tab" className={tab === 'test' ? 'tab active-tab' : 'tab'} onClick={() => setTab('test')} aria-selected={tab === 'test'}>Testar assistente</button>
            <button role="tab" className={tab === 'publish' ? 'tab active-tab' : 'tab'} onClick={() => setTab('publish')} aria-selected={tab === 'publish'}>Publicar</button>
            <button role="tab" className={tab === 'history' ? 'tab active-tab' : 'tab'} onClick={() => { setTab('history'); fetchConversations(selected!.id); }} aria-selected={tab === 'history'}>Histórico</button>
            </nav>

            {tab === 'overview' && (
              <div className="columns">
                <div className="panel">
                  <h2>Sobre seu negócio</h2>
                  <p className="muted">Essas informações ajudam a identificar seu assistente.</p>

                  <label>
                    Nome do assistente
                    <input
                      value={selected.name}
                      onChange={(e) => setSelected({ ...selected, name: e.target.value })}
                      onBlur={(e) => update({ name: e.target.value })}
                    />
                  </label>

                  <label>
                    Nome da empresa
                    <input
                      value={selected.business_name}
                      placeholder="Ex.: Café da Praça"
                      onChange={(e) => setSelected({ ...selected, business_name: e.target.value })}
                      onBlur={(e) => update({ business_name: e.target.value })}
                    />
                  </label>

                  <label>
                    Descrição
                    <textarea
                      value={selected.description}
                      placeholder="O que sua empresa faz?"
                      onChange={(e) => setSelected({ ...selected, description: e.target.value })}
                      onBlur={(e) => update({ description: e.target.value })}
                    />
                  </label>

                  <label>
                    Como o assistente deve responder?
                    <textarea
                      value={selected.instructions}
                      onChange={(e) => setSelected({ ...selected, instructions: e.target.value })}
                      onBlur={(e) => update({ instructions: e.target.value })}
                    />
                  </label>

                  <label>
                    Mensagem de boas-vindas
                    <input
                      value={selected.welcome_message}
                      onChange={(e) => setSelected({ ...selected, welcome_message: e.target.value })}
                      onBlur={(e) => update({ welcome_message: e.target.value })}
                    />
                  </label>

                  <label>
                    Cor principal
                    <div className="color-input">
                      <input
                        type="color"
                        value={selected.color}
                        onChange={(e) => {
                          const value = e.target.value
                          setSelected({ ...selected, color: value })
                          update({ color: value })
                        }}
                      />
                      <span>{selected.color}</span>
                    </div>
                  </label>

                  <label>
                    Domínios autorizados do widget
                    <input
                      value={(selected.allowed_domains || []).join(', ')}
                      placeholder="https://meusite.com, https://loja.meusite.com"
                      onBlur={(e) => update({
                        allowed_domains: e.target.value
                          .split(',')
                          .map((domain) => domain.trim())
                          .filter(Boolean),
                      })}
                      onChange={(e) => setSelected({
                        ...selected,
                        allowed_domains: e.target.value
                          .split(',')
                          .map((domain) => domain.trim())
                          .filter(Boolean),
                      })}
                    />
                  </label>
                </div>

                <div className="panel tip-panel">
                  <span className="stat-icon purple">✦</span>
                  <h3>Um bom assistente começa com boas informações</h3>
                  <p>Descreva seus serviços, horários, políticas e dúvidas frequentes. Depois, envie documentos na base de conhecimento.</p>
                  <button className="secondary" onClick={() => setTab('knowledge')}>Adicionar informações →</button>
                </div>
              </div>
            )}

            {tab === 'knowledge' && (
              <div className="panel knowledge-panel">
                <h2>Ensine seu assistente</h2>
                <p className="muted">Adicione documentos para que o chatbot responda com informações do seu negócio. PDF, TXT, MD e CSV (máx. 5 MB).</p>

                <label className="upload-zone" aria-busy={uploading}>
                  <span className="upload-icon">↑</span>
                  <strong>{uploading ? 'Enviando documento…' : 'Arraste arquivos ou clique para selecionar'}</strong>
                  <small>PDF, TXT, MD ou CSV • até 5 MB</small>
                  <input
                    type="file"
                    accept=".pdf,.txt,.md,.csv,application/pdf"
                    disabled={uploading}
                    onChange={(e) => upload(e.target.files?.[0])}
                  />
                </label>

                <div className="doc-list">
                  <div className="doc-row">
                    <span>▤</span>
                    <strong>Documentos carregados</strong>
                    <span>{documentsLoading ? 'Carregando…' : documents.length}</span>
                  </div>
                  {!documentsLoading && documents.length === 0 && (
                    <p className="muted">Nenhum documento enviado. Adicione arquivos para ensinar o assistente.</p>
                  )}
                  {documents.map((document) => {
                      const status = document.indexing_status ?? 'ready'
                      const isFailed = status === 'failed'
                      const isProcessing = status === 'processing'
                      const isPending = status === 'pending'
                      const showRetry = isFailed && document.index_job
                      const showReindex = !isProcessing && !isPending

                      return (
                        <div className="document-row" key={document.id}>
                          <span className="document-icon">▤</span>
                          <div>
                            <strong>{document.name}</strong>
                            <small>
                              {document.size_chars.toLocaleString('pt-BR')} caracteres
                              {document.created_at ? ` • ${new Date(document.created_at).toLocaleDateString('pt-BR')}` : ''}
                            </small>
                            <span className={`status-badge ${status}`}>
                              {status === 'ready' && 'Indexado'}
                              {status === 'processing' && 'Processando…'}
                              {status === 'pending' && 'Pendente'}
                              {status === 'failed' && 'Falhou'}
                              {status !== 'ready' && status !== 'processing' && status !== 'pending' && status !== 'failed' && status}
                            </span>
                            {document.index_job && document.index_job.last_error && (
                              <small className="error-detail">{document.index_job.last_error}</small>
                            )}
                          </div>
                          <div className="document-actions">
                            {showReindex && (
                              <button
                                type="button"
                                className="secondary"
                                onClick={() => reindexDocument(document)}
                                disabled={isProcessing || isPending}
                                aria-label={`Reindexar documento ${document.name}`}
                              >
                                Reindexar
                              </button>
                            )}
                            {showRetry && (
                              <button
                                type="button"
                                className="secondary"
                                onClick={() => retryDocument(document)}
                                disabled={isProcessing || isPending}
                                aria-label={`Tentar novamente ${document.name}`}
                              >
                                Tentar novamente
                              </button>
                            )}
                            <button
                              type="button"
                              className="danger document-delete"
                              onClick={() => removeDocument(document)}
                              aria-label={`Excluir documento ${document.name}`}
                              data-testid={`delete-document-${document.id}`}
                            >
                              Excluir
                            </button>
                          </div>
                        </div>
                      )
                    })}
                </div>
              </div>
            )}

            {tab === 'test' && (
              <div className="panel test-panel">
                <div className="test-heading">
                  <div>
                    <h2>Teste seu assistente</h2>
                    <p className="muted">Converse com ele antes de publicar.</p>
                  </div>
                  <button className="secondary" onClick={() => {
                    showConfirm(
                      'Limpar conversa',
                      'Limpar a conversa e começar do zero?',
                      () => {
                        setMessages([]);
                        setConversation(null);
                        setSources([]);
                        setRetrievalMode('');
                        setProviderStatus('');
                      },
                      'primary'
                    )
                  }}>Limpar conversa</button>
                </div>

                {error && (
                  <div className="toast error" role="alert">
                    {error}
                    <button onClick={() => setError('')} aria-label="Fechar">×</button>
                  </div>
                )}

                {providerStatus === 'fallback' && (
                  <div className="toast warning" role="alert">
                    ⚠ IA indisponível — exibindo mensagem de fallback
                    <button onClick={() => setProviderStatus('')} aria-label="Fechar">×</button>
                  </div>
                )}

                <div className="chat-window">
                  {messages.length === 0 && (
                    <div className="chat-welcome">
                      <span style={{ color: selected.color }}>✳</span>
                      <h3>{selected.name}</h3>
                      <p>{selected.welcome_message}</p>
                    </div>
                  )}

                  {messages.map((message, index) => (
                    <div key={`${message.role}-${index}`} className={`message ${message.role}`}>
                      <div className="message-content">{message.content}</div>
                      {/* Show sources for assistant messages */}
                      {message.role === 'assistant' && index === messages.length - 1 && sources.length > 0 && (
                        <div className="message-sources">
                          <details>
                            <summary>Fontes ({sources.length})</summary>
                            <ul>
                              {sources.map((source, i) => (
                                <li key={i}>
                                  <strong>{source.document_name}</strong>
                                  <span className="source-excerpt">{source.excerpt}</span>
                                </li>
                              ))}
                            </ul>
                          </details>
                        </div>
                      )}
                    </div>
                  ))}

                  {busy && <div className="message assistant"><span className="thinking">Pensando…</span></div>}
                </div>

                {retrievalMode && (
                  <div className="retrieval-info">
                    <span className="retrieval-badge">{retrievalMode.toUpperCase()}</span>
                    <span className="muted">Modo de recuperação</span>
                  </div>
                )}

                <form className="chat-form" onSubmit={send}>
                  <input
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault();
                        if (!busy && question.trim()) {
                          send(e);
                        }
                      }
                    }}
                    placeholder="Escreva uma mensagem… (Enter para enviar, Shift+Enter para nova linha)"
                    maxLength={4000}
                    disabled={busy}
                  />
                  <button className="primary" disabled={busy || !question.trim()}>
                    {busy ? 'Enviando…' : 'Enviar ↑'}
                  </button>
                </form>
              </div>
            )}

            {tab === 'publish' && selected && (
              <div className="panel publish-panel">
                <span className="stat-icon green">↗</span>
                <h2>Publique em seu site</h2>

                {/* Status Section */}
                <div className="publish-status">
                  <div className="status-card">
                    <div className={`status-badge ${publishingStatus?.is_published ? 'published' : 'unpublished'}`}>
                      {publishingStatus?.is_published ? 'Publicado' : 'Não publicado'}
                    </div>
                    <div className="status-detail">
                      <strong>Status:</strong> {publishingStatus?.is_published ? 'Disponível publicamente' : 'Privado — apenas você pode testar'}
                    </div>
                    {publishingStatus?.published_at && (
                      <div className="status-detail">
                        <strong>Publicado em:</strong>{' '}
                        {new Date(publishingStatus.published_at).toLocaleString('pt-BR')}
                      </div>
                    )}
                    <div className="status-card">
                      <div className={`status-badge ${selected.is_active ? 'active' : 'inactive'}`}>
                        {selected.is_active ? 'Ativo' : 'Inativo'}
                      </div>
                      <div className="status-detail">
                        <strong>Estado:</strong> {selected.is_active ? 'O chatbot está habilitado' : 'O chatbot está desabilitado — publique apenas quando ativo'}
                      </div>
                    </div>
                  </div>
                </div>

                {/* Actions Section */}
                {!publishingLoading && publishingStatus && (
                  <div className="publish-actions">
                    {publishingStatus.is_published ? (
                      <button
                        className="danger"
                        onClick={() => {
                          showConfirm(
                            'Despublicar chatbot',
                            'Tem certeza que deseja despublicar este chatbot? Ele não estará mais acessível publicamente.',
                            () => void unpublishBot(selected.id)
                          )
                        }}
                        disabled={!selected.is_active}
                      >
                        Despublicar
                      </button>
                    ) : (
                      <button
                        className="primary"
                        onClick={() => {
                          if (!selected.is_active) {
                            setPublishingError('O chatbot precisa estar ativo para ser publicado. Ative-o na configuração.')
                            return
                          }
                          void publishBot(selected.id)
                        }}
                        disabled={!selected.is_active}
                      >
                        Publicar
                      </button>
                    )}
                    {!selected.is_active && (
                      <span className="muted small">Ative o chatbot na aba Configuração para poder publicá-lo.</span>
                    )}
                  </div>
                )}

                {publishingLoading && <div className="publish-loading">Processando…</div>}

                {publishingError && (
                  <div className="toast warning" style={{ marginTop: 16 }}>
                    {publishingError}
                    <button type="button" onClick={() => setPublishingError('')}>×</button>
                  </div>
                )}

                {/* Embed Snippet Section */}
                {publishingStatus && (
                  <div className="publish-snippet">
                    <h3>Código de incorporação</h3>
                    <p className="muted">
                      Copie e cole este código antes do fechamento da tag <code>&lt;/body&gt;</code> no seu site.
                    </p>
                    <div className="snippet-container">
                      <pre>{publishingStatus.embed_snippet}</pre>
                      <button
                        className="copy-button"
                        onClick={copyEmbedSnippet}
                        aria-label={copiedSnippet ? 'Copiado!' : 'Copiar para a área de transferência'}
                      >
                        {copiedSnippet ? '✓ Copiado!' : 'Copiar'}
                      </button>
                    </div>
                  </div>
                )}

                {/* Widget Preview Section */}
                {publishingStatus?.is_published && publishingStatus?.public_url && (
                  <div className="publish-preview">
                    <h3>Pré-visualização do widget</h3>
                    <p className="muted">
                      Teste o widget publicado abaixo. Esta pré-visualização carrega o widget real do seu chatbot.
                    </p>
                    <div className="preview-container">
                      <iframe
                        src={`${publishingStatus.public_url}?preview=true`}
                        title={`Preview do chatbot ${selected.name}`}
                        allow="clipboard-write"
                        sandbox="allow-scripts allow-same-origin allow-forms allow-popups"
                      />
                    </div>
                  </div>
                )}

                {/* Publishing Checklist */}
                <div className="publish-checklist">
                  <h3>Checklist de publicação</h3>
                  {[
                    { label: 'Nome do assistente configurado', done: selected.name.trim().length > 0 },
                    { label: 'Mensagem de boas-vindas configurada', done: selected.welcome_message.trim().length > 0 },
                    { label: 'Instruções adicionadas', done: selected.instructions.trim().length > 0 },
                    { label: 'Base de conhecimento com documentos', done: documents.length > 0 },
                    { label: 'Domínios do widget configurados', done: (selected.allowed_domains || []).length > 0 },
                    { label: 'Chatbot ativo', done: selected.is_active },
                  ].map((item) => (
                    <div className={`checklist-item ${item.done ? 'done' : ''}`} key={item.label}>
                      <span aria-hidden="true">{item.done ? '✓' : '○'}</span>
                      <strong>{item.label}</strong>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {tab === 'history' && selected && (
              <div className="panel history-panel">
                <span className="stat-icon blue">◷</span>
                <h2>Histórico de conversas</h2>

                {conversationsError && (
                  <div className="toast error" role="alert">
                    {conversationsError}
                    <button type="button" onClick={() => setConversationsError('')}>×</button>
                  </div>
                )}

                {/* Conversation List */}
                {selectedConversation ? (
                  <div className="history-detail">
                    <div className="history-header">
                      <button className="back-button" onClick={() => setSelectedConversation(null)}>← Voltar</button>
                      <div className="conversation-meta">
                        <strong>Conversa #{selectedConversation.id}</strong>
                        <span className="muted">Visitante: {selectedConversation.visitor_id.slice(0, 8)}…</span>
                        <span className="muted">Iniciada em: {new Date(selectedConversation.created_at).toLocaleString('pt-BR')}</span>
                      </div>
                    </div>

                    {conversationMessagesError && (
                      <div className="toast error" role="alert">
                        {conversationMessagesError}
                        <button type="button" onClick={() => setConversationMessagesError('')}>×</button>
                      </div>
                    )}

                    <div className="conversation-messages">
                      {selectedConversation.messages.length === 0 ? (
                        <div className="empty-state">
                          <p className="muted">Nenhuma mensagem nesta conversa.</p>
                        </div>
                      ) : (
                        selectedConversation.messages.map((message, index) => (
                          <div key={`${message.id}-${index}`} className={`message ${message.role}`}>
                            <div className="message-header">
                              <span className="message-role">{message.role === 'user' ? 'Visitante' : 'Assistente'}</span>
                              <span className="message-time">{new Date(message.created_at).toLocaleTimeString('pt-BR')}</span>
                            </div>
                            <div className="message-content">{message.content}</div>
                          </div>
                        ))
                      )}
                    </div>

                    {conversationMessagesNextCursor && !conversationMessagesLoading && (
                      <button
                        className="load-more"
                        onClick={loadMoreConversationMessages}
                        disabled={conversationMessagesLoading}
                      >
                        Carregar mensagens anteriores
                      </button>
                    )}

                    {conversationMessagesLoading && <div className="loading">Carregando…</div>}

                    <div className="history-actions">
                      <button
                        className="danger"
                        onClick={() => setShowDeleteConfirm(selectedConversation!.id)}
                      >
                        Excluir conversa
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="history-list">
                    {conversations.length === 0 && !conversationsLoading ? (
                      <div className="empty-state">
                        <div className="empty-icon">◷</div>
                        <h3>Nenhuma conversa encontrada</h3>
                        <p className="muted">As conversas aparecerão aqui quando visitantes interagirem com seu chatbot publicado.</p>
                      </div>
                    ) : (
                      <>
                        <ul className="conversations-list">
                          {conversations.map((conversation) => (
                            <li key={conversation.id} className="conversation-item" onClick={() => openConversation(conversation.id)}>
                              <div className="conversation-info">
                                <div className="conversation-id">Conversa #{conversation.id}</div>
                                <div className="conversation-meta-row">
                                  <span className="visitor-id">Visitante: {conversation.visitor_id.slice(0, 8)}…</span>
                                  <span className="message-count">{conversation.message_count} mensagens</span>
                                </div>
                                <div className="conversation-meta-row">
                                  <span className="created-at">{new Date(conversation.created_at).toLocaleString('pt-BR')}</span>
                                  {conversation.last_message && (
                                    <span className="last-message-preview">{conversation.last_message.role === 'user' ? '👤' : '🤖'} {conversation.last_message.content.slice(0, 60)}{conversation.last_message.content.length > 60 ? '…' : ''}</span>
                                  )}
                                </div>
                              </div>
                              <span className="chevron">→</span>
                            </li>
                          ))}
                        </ul>

                        {conversationsNextCursor && !conversationsLoading && (
                          <button
                            className="load-more"
                            onClick={loadMoreConversations}
                            disabled={conversationsLoading}
                          >
                            Carregar mais conversas
                          </button>
                        )}

                        {conversationsLoading && <div className="loading">Carregando…</div>}
                      </>
                    )}
                  </div>
                )}

                {/* Delete Confirmation Modal */}
                {showDeleteConfirm && (
                  <div className="modal-backdrop" onClick={() => setShowDeleteConfirm(null)}>
                    <div className="modal" role="dialog" aria-modal="true" aria-labelledby="delete-confirm-title" onClick={(event) => event.stopPropagation()}>
                      <div className="modal-header">
                        <h3 id="delete-confirm-title">Excluir conversa</h3>
                      </div>
                      <p>Tem certeza que deseja excluir a conversa #{showDeleteConfirm}? Esta ação não pode ser desfeita.</p>
                      <div className="modal-actions">
                        <button className="secondary" type="button" onClick={() => setShowDeleteConfirm(null)}>
                          Cancelar
                        </button>
                        <button className="danger" type="button" onClick={() => deleteConversation(selected!.id, showDeleteConfirm)}>
                          Excluir
                        </button>
                      </div>
                    </div>
                  </div>
                )}

                {/* Generic Confirmation Modal */}
                {confirmModal && (
                  <div data-testid="confirm-modal" style={{ position: 'fixed', top: 0, left: 0, width: '100%', height: '100%', background: 'rgba(0,0,0,0.5)', zIndex: 9999 }}>
                    <div style={{ position: 'absolute', top: '50%', left: '50%', transform: 'translate(-50%,-50%)', background: 'white', padding: '20px', borderRadius: '8px' }}>
                      <h3>{confirmModal.title}</h3>
                      <p>{confirmModal.message}</p>
                      <button onClick={closeConfirm}>Cancelar</button>
                      <button onClick={confirmModal.onConfirm}>{confirmModal.title.startsWith('Excluir') ? 'Excluir' : 'Confirmar'}</button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </section>
        )}
      </main>

      {/* Delete Confirmation Modal */}
      {showDeleteConfirm && (
        <div className="modal-backdrop" onClick={() => setShowDeleteConfirm(null)}>
          <div className="modal" role="dialog" aria-modal="true" aria-labelledby="delete-confirm-title" onClick={(event) => event.stopPropagation()}>
            <div className="modal-header">
              <h3 id="delete-confirm-title">Excluir conversa</h3>
            </div>
            <p>Tem certeza que deseja excluir a conversa #{showDeleteConfirm}? Esta ação não pode ser desfeita.</p>
            <div className="modal-actions">
              <button className="secondary" type="button" onClick={() => setShowDeleteConfirm(null)}>
                Cancelar
              </button>
              <button className="danger" type="button" onClick={() => deleteConversation(selected!.id, showDeleteConfirm)}>
                Excluir
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Generic Confirmation Modal */}
      {confirmModal && (
        <div data-testid="confirm-modal" style={{ position: 'fixed', top: 0, left: 0, width: '100%', height: '100%', background: 'rgba(0,0,0,0.5)', zIndex: 9999 }}>
          <div style={{ position: 'absolute', top: '50%', left: '50%', transform: 'translate(-50%,-50%)', background: 'white', padding: '20px', borderRadius: '8px' }}>
            <h3>{confirmModal.title}</h3>
            <p>{confirmModal.message}</p>
            <button onClick={closeConfirm}>Cancelar</button>
            <button onClick={confirmModal.onConfirm}>{confirmModal.title.startsWith('Excluir') ? 'Excluir' : 'Confirmar'}</button>
          </div>
        </div>
      )}
    </div>
  )
}
