import { useState, useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Save, Loader2, Check, Wifi, Eye, EyeOff, Shield, SlidersHorizontal,
  Shuffle, ExternalLink, Trash2, FileCog, RefreshCw,
  Terminal, ChevronDown, Sparkles, Waves, Cloud, Gem, Moon,
} from 'lucide-react'
import { useSettings } from '@/lib/useSharedQueries'
import { api, type AiRoutingProfileInput, type SettingsState } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { AnchorWrap } from '@/lib/useCardFlash'
import { copyText } from '@/lib/clipboard'

// 统一的输入框样式(与项目其他设置页一致)
const INPUT_CLS =
  'w-full h-9 px-2.5 rounded-lg bg-base border-0 ring-1 ring-border/30 text-xs font-mono text-foreground placeholder:text-muted/30 focus:outline-none focus:ring-2 focus:ring-accent/30 transition-shadow'

// 空/非法输入 → undefined (后端保持原值), 合法正整数 → int
const toPositiveInt = (v: string) => {
  const n = parseInt(v, 10)
  return Number.isInteger(n) && n > 0 ? n : undefined
}

// 允许 0 (0=关闭): 轮次检查点等"0 有语义"的数值输入
const toIntAllowZero = (v: string) => {
  const n = parseInt(v, 10)
  return Number.isInteger(n) && n >= 0 ? n : undefined
}

const CODEX_PROVIDER = 'codex_cli'
const CLAUDE_PROVIDER = 'claude_cli'
const GEMINI_PROVIDER = 'gemini_cli'
const OPENAI_PROVIDER = 'openai'
const OPENAI_COMPAT_PROVIDER = 'openai_compat'
const CODEX_COMMAND = 'codex'
const CLAUDE_COMMAND = 'claude'
const GEMINI_COMMAND = 'gemini'
const DEFAULT_CODEX_MODEL = 'gpt-5.6-sol'
const DEFAULT_CODEX_REASONING_EFFORT = 'xhigh'
const DEFAULT_REASONING_EFFORT = 'high'
const CLAUDE_MODEL_SUGGESTIONS = ['', 'claude-sonnet-4-6', 'claude-opus-4-6']
const GEMINI_MODEL_SUGGESTIONS = ['', 'gemini-2.5-pro', 'gemini-2.5-flash']
const EMPTY_CUSTOM_DRAFT = { provider: OPENAI_COMPAT_PROVIDER, baseUrl: '', model: '', protocol: 'chat_completions' }
const SAVED_CODEX_OPTION_VALUE = '__saved_codex_config__'
const CODEX_REASONING_LABELS: Record<string, string> = {
  high: '高',
  xhigh: '极高',
}

type CodexModelOption = { label: string; value: string; model: string; effort: string; hint: string }

const CODEX_MODEL_OPTIONS: CodexModelOption[] = [
  { label: 'GPT-5.6 Sol · 极高（推荐）', value: 'gpt-5.6-sol:xhigh', model: 'gpt-5.6-sol', effort: 'xhigh', hint: '旗舰档，适合复杂金融分析与专业任务' },
  { label: 'GPT-5.6 Terra · 极高', value: 'gpt-5.6-terra:xhigh', model: 'gpt-5.6-terra', effort: 'xhigh', hint: '平衡智能、速度与使用成本' },
  { label: 'GPT-5.6 Luna · 极高', value: 'gpt-5.6-luna:xhigh', model: 'gpt-5.6-luna', effort: 'xhigh', hint: '适合成本敏感与高频分析任务' },
  { label: 'gpt-5.5 · 高', value: 'gpt-5.5:high', model: 'gpt-5.5', effort: 'high', hint: '使用 gpt-5.5 + high 推理档' },
  { label: 'gpt-5.5 · 极高', value: 'gpt-5.5:xhigh', model: 'gpt-5.5', effort: 'xhigh', hint: '使用 gpt-5.5 + xhigh 推理档' },
  { label: '跟随本机 Codex 默认', value: '', model: '', effort: '', hint: '使用本机 Codex CLI 配置的默认模型与推理强度' },
]

const codexModelLabel = (model?: string, effort?: string) => {
  if (!model && !effort) return '默认模型'
  const modelLabel = model || '默认模型'
  const effortLabel = effort ? CODEX_REASONING_LABELS[effort] ?? effort : ''
  return effortLabel ? `${modelLabel} · ${effortLabel}` : modelLabel
}

type AiPreset = {
  label: string
  provider?: string
  url: string
  model: string
  protocol?: 'chat_completions' | 'responses'
  codexCommand?: string
  website: string
  websiteLabel: string
  description: string
  custom?: boolean
  icon: React.ComponentType<{ className?: string }>
}

// 预设卡副行: 服务端点一眼可辨 (自定义/本机 CLI 无域名时给语义文案)
const presetMeta = (p: AiPreset) => {
  if (p.custom) return '手动配置'
  if (p.provider === CODEX_PROVIDER) return '本机 codex exec'
  if (p.provider === CLAUDE_PROVIDER) return '本机 claude -p'
  if (p.provider === GEMINI_PROVIDER) return '本机 gemini -p'
  try {
    return new URL(p.url).hostname
  } catch {
    return p.url
  }
}

const PRESETS: AiPreset[] = [
  { label: '自定义', url: '', model: '', website: '', websiteLabel: '', description: '不自动填充任何配置，完全手动填写 API 地址、模型和密钥。', custom: true, icon: SlidersHorizontal },
  { label: 'DeepSeek', url: 'https://api.deepseek.com', model: 'deepseek-v4-pro', website: 'https://www.deepseek.com/', websiteLabel: 'deepseek.com', description: 'DeepSeek 官方 OpenAI 兼容接口。', icon: Waves },
  { label: '通义千问', url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-3.6plus', website: 'https://tongyi.aliyun.com/', websiteLabel: 'tongyi.aliyun.com', description: '阿里云 DashScope 兼容模式接口。', icon: Cloud },
  { label: '智谱 GLM', url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-5.2', website: 'https://open.bigmodel.cn/', websiteLabel: 'open.bigmodel.cn', description: '智谱 AI 官方 OpenAI 兼容接口。', icon: Gem },
  { label: 'Kimi', url: 'https://api.moonshot.cn/v1', model: 'kimi-k2.7-code', website: 'https://platform.moonshot.cn/', websiteLabel: 'platform.moonshot.cn', description: '月之暗面 Moonshot 官方 OpenAI 兼容接口，支持超长上下文。', icon: Moon },
  { label: 'Codex CLI', provider: CODEX_PROVIDER, url: '', model: DEFAULT_CODEX_MODEL, codexCommand: CODEX_COMMAND, website: 'https://developers.openai.com/codex/noninteractive', websiteLabel: 'codex exec', description: '调用本机 Codex CLI 的 codex exec, 适合已登录 ChatGPT/Codex 的本地环境。', icon: Terminal },
  { label: 'Claude Code CLI', provider: CLAUDE_PROVIDER, url: '', model: '', website: 'https://docs.anthropic.com/en/docs/claude-code/cli-reference', websiteLabel: 'claude -p', description: '调用本机 Claude Code CLI (隔离空目录 + 禁用宿主工具), 适合已登录 Claude 的本地环境。', icon: Terminal },
  { label: 'Gemini CLI', provider: GEMINI_PROVIDER, url: '', model: '', website: 'https://github.com/google-gemini/gemini-cli', websiteLabel: 'gemini -p', description: '调用本机 Gemini CLI (隔离空目录 + stdin 传参), 适合已登录 Google 或配置 GEMINI_API_KEY 的本地环境。', icon: Terminal },
]

const findPreset = (provider: string, baseUrl: string, codexCommand: string) => PRESETS.find(p => {
  if (p.custom || (p.provider ?? OPENAI_COMPAT_PROVIDER) !== provider) return false
  if (provider === CODEX_PROVIDER) return p.codexCommand === codexCommand
  if (provider === CLAUDE_PROVIDER || provider === GEMINI_PROVIDER) return true
  return p.url === baseUrl
}) ?? PRESETS[0]

function apiOrigin(baseUrl = '') {
  try {
    const { protocol, origin } = new URL(baseUrl)
    return protocol === 'http:' || protocol === 'https:' ? origin : ''
  } catch {
    return ''
  }
}

export function SettingsAIPanel({ highlight }: { highlight?: string } = {}) {
  const qc = useQueryClient()
  const settings = useSettings()
  const s = settings.data

  const [provider, setProvider] = useState(OPENAI_COMPAT_PROVIDER)
  const [protocol, setProtocol] = useState('chat_completions')
  const [baseUrl, setBaseUrl] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [model, setModel] = useState('')
  const [reasoningEffort, setReasoningEffort] = useState(DEFAULT_REASONING_EFFORT)
  const [codexModel, setCodexModel] = useState('')
  const [codexReasoningEffort, setCodexReasoningEffort] = useState('')
  const [codexCommand, setCodexCommand] = useState(CODEX_COMMAND)
  const [claudeModel, setClaudeModel] = useState('')
  const [geminiModel, setGeminiModel] = useState('')
  const [customUa, setCustomUa] = useState(false)
  const [userAgent, setUserAgent] = useState('')
  const [maxOutputTokens, setMaxOutputTokens] = useState('')
  const [contextWindow, setContextWindow] = useState('')
  const [roundCheckpoint, setRoundCheckpoint] = useState('')
  const [showKey, setShowKey] = useState(false)
  const [saved, setSaved] = useState(false)
  const [confirmClear, setConfirmClear] = useState(false)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [routingOpen, setRoutingOpen] = useState(false)
  const [pathCopied, setPathCopied] = useState(false)
  const [reloaded, setReloaded] = useState(false)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState<{ ok: boolean; msg: string } | null>(null)
  const [selectedPresetLabel, setSelectedPresetLabel] = useState(PRESETS[0].label)
  const customDraft = useRef({ ...EMPTY_CUSTOM_DRAFT })
  const draftsInitialized = useRef(false)
  // 用户一旦手动交互过(选预设/改字段), settings 快照到达或刷新时不再整段重置表单。
  const userEditedRef = useRef(false)

  const isCodexProvider = provider === CODEX_PROVIDER
  const isClaudeProvider = provider === CLAUDE_PROVIDER
  const isGeminiProvider = provider === GEMINI_PROVIDER
  const isCliProvider = isCodexProvider || isClaudeProvider || isGeminiProvider
  const isOpenAIProvider = provider === OPENAI_PROVIDER
  const savedCodexProvider = s?.ai_provider === CODEX_PROVIDER
  const savedClaudeProvider = s?.ai_provider === CLAUDE_PROVIDER
  const savedGeminiProvider = s?.ai_provider === GEMINI_PROVIDER
  const savedCliProvider = savedCodexProvider || savedClaudeProvider || savedGeminiProvider
  const configured = s?.ai_configured ?? (savedCliProvider ? true : s?.has_ai_key)
  const selectedPreset = PRESETS.find(p => p.label === selectedPresetLabel) ?? PRESETS[0]
  const savedCodexModel = s?.ai_codex_model ?? (savedCodexProvider ? (s?.ai_model ?? '') : '')
  const savedCodexEffort = s?.ai_codex_reasoning_effort ?? ''
  const savedCodexOptionKnown = CODEX_MODEL_OPTIONS.some(option =>
    option.model === savedCodexModel && option.effort === savedCodexEffort,
  )
  const savedCodexOption: CodexModelOption | null =
    (savedCodexModel || savedCodexEffort) && !savedCodexOptionKnown
      ? {
          label: `${codexModelLabel(savedCodexModel, savedCodexEffort)}（当前配置）`,
          value: SAVED_CODEX_OPTION_VALUE,
          model: savedCodexModel,
          effort: savedCodexEffort,
          hint: '保留项目中已保存的模型与推理档；此兼容项不可编辑',
        }
      : null
  const codexModelOptions = savedCodexOption
    ? [savedCodexOption, ...CODEX_MODEL_OPTIONS]
    : CODEX_MODEL_OPTIONS
  const selectedCodexModelOption = codexModelOptions.find(option =>
    option.model === codexModel && option.effort === codexReasoningEffort,
  ) ?? CODEX_MODEL_OPTIONS[0]
  const codexModelSelectValue = selectedCodexModelOption.value
  const draftApiKey = apiKey.trim()
  const activeOrigin = apiOrigin(baseUrl)
  // 留空复用已保存的 Key 只适用于同一 API 主机，否则可能把旧 Key 发给另一个服务商。
  const canReuseSavedKey = !!s?.has_ai_key && !!activeOrigin && activeOrigin === apiOrigin(s.ai_base_url)
  const needsNewKey = !!s?.has_ai_key && !canReuseSavedKey
  const hasApiConfig = !!baseUrl.trim() && !!model.trim()
  const canSave = isCliProvider || (hasApiConfig && (!!draftApiKey || (!!s && !needsNewKey)))
  const canTest = isCliProvider || (hasApiConfig && (!!draftApiKey || canReuseSavedKey))

  // 表单 ← settings 快照的单向同步 (初次加载与「从文件重新加载」共用)
  const syncFormFromSettings = (st: SettingsState) => {
    // 未配置过 AI (无 api_key): 字段留空, 默认选中"自定义"预设, 不预填充后端默认值
    const unconfigured = !st.has_ai_key && !st.ai_configured
    const savedProvider = st.ai_provider ?? OPENAI_COMPAT_PROVIDER
    const savedIsCli = savedProvider === CODEX_PROVIDER || savedProvider === CLAUDE_PROVIDER || savedProvider === GEMINI_PROVIDER
    const savedBaseUrl = unconfigured ? '' : (st.ai_base_url ?? '')
    const savedOpenAIModel = unconfigured ? '' : (st.ai_openai_model ?? (!savedIsCli ? st.ai_model : '') ?? '')
    const savedProtocol = st.ai_protocol ?? 'chat_completions'
    const savedPreset = unconfigured ? PRESETS[0] : findPreset(savedProvider, savedBaseUrl, st.ai_codex_command ?? CODEX_COMMAND)
    if (!draftsInitialized.current) {
      const apiProvider = savedIsCli
        ? (savedBaseUrl === 'https://api.openai.com/v1' ? OPENAI_PROVIDER : OPENAI_COMPAT_PROVIDER)
        : savedProvider
      if (findPreset(apiProvider, savedBaseUrl, CODEX_COMMAND).custom) {
        customDraft.current = { provider: apiProvider, baseUrl: savedBaseUrl, model: savedOpenAIModel, protocol: savedProtocol }
      }
      draftsInitialized.current = true
    }
    setProvider(savedProvider)
    setSelectedPresetLabel(savedPreset.label)
    setProtocol(savedIsCli ? 'chat_completions' : savedProtocol)
    setBaseUrl(savedBaseUrl)
    setModel(savedOpenAIModel)
    setReasoningEffort(st.ai_reasoning_effort ?? DEFAULT_REASONING_EFFORT)
    setCodexModel(st.ai_codex_model ?? (savedProvider === CODEX_PROVIDER ? st.ai_model : '') ?? '')
    setCodexReasoningEffort(st.ai_codex_reasoning_effort ?? '')
    setCodexCommand(st.ai_codex_command ?? CODEX_COMMAND)
    setClaudeModel(st.ai_claude_model ?? (savedProvider === CLAUDE_PROVIDER ? st.ai_model : '') ?? '')
    setGeminiModel(st.ai_gemini_model ?? (savedProvider === GEMINI_PROVIDER ? st.ai_model : '') ?? '')
    const ua = st.ai_user_agent ?? ''
    setCustomUa(!!ua)
    setUserAgent(ua)
    setMaxOutputTokens(String(st.ai_max_output_tokens ?? 16384))
    setContextWindow(String(st.ai_context_window ?? 128000))
    setRoundCheckpoint(String(st.ai_round_checkpoint ?? 100))
    setApiKey('')
  }

  useEffect(() => {
    if (!s) return
    // 用户已交互: 表单是用户草稿, 晚到/重复的 settings 快照不得覆盖
    // (保存成功后的字段同步由 save onSuccess 负责, 清空由 clear 负责)。
    if (userEditedRef.current) return
    syncFormFromSettings(s)
  }, [s])

  // 「从文件重新加载」: 用户外部编辑 secrets.json 后, 显式重读磁盘并覆盖表单。
  // 后端按 mtime 签名缓存失效, refetch 即取到最新文件内容, 无需重启服务。
  const reloadFromFile = async () => {
    userEditedRef.current = false
    draftsInitialized.current = false
    setTestResult(null)
    try {
      const fresh = await settings.refetch()
      if (fresh.data) syncFormFromSettings(fresh.data)
      setReloaded(true)
      window.setTimeout(() => setReloaded(false), 2000)
    } finally {
      draftsInitialized.current = true
    }
  }

  const copySecretsPath = async () => {
    if (!s?.secrets_path) return
    if (await copyText(s.secrets_path)) {
      setPathCopied(true)
      window.setTimeout(() => setPathCopied(false), 2000)
    }
  }

  const activeCliModel = isCodexProvider ? codexModel : isClaudeProvider ? claudeModel : isGeminiProvider ? geminiModel : model
  const activeCliCommand = isCodexProvider ? CODEX_COMMAND : isClaudeProvider ? CLAUDE_COMMAND : GEMINI_COMMAND

  const payload = () => ({
    provider,
    base_url: baseUrl,
    api_key: draftApiKey || undefined,
    model: isCliProvider ? activeCliModel : model,
    ...(!isCliProvider ? { protocol } : {}),
    ...(isOpenAIProvider ? { reasoning_effort: reasoningEffort } : {}),
    codex_command: isCodexProvider ? CODEX_COMMAND : codexCommand,
    codex_reasoning_effort: isCodexProvider ? codexReasoningEffort : '',
    ...(isClaudeProvider ? { claude_command: CLAUDE_COMMAND } : {}),
    ...(isGeminiProvider ? { gemini_command: GEMINI_COMMAND } : {}),
    user_agent: customUa ? userAgent : '',
    max_output_tokens: toPositiveInt(maxOutputTokens),
    context_window: toPositiveInt(contextWindow),
    round_checkpoint: toIntAllowZero(roundCheckpoint),
  })

  const save = useMutation({
    mutationFn: () => api.saveAiSettings(payload()),
    onSuccess: (result) => {
      setSaved(true)
      setApiKey('')
      qc.setQueryData<SettingsState>(QK.settings, prev => prev ? {
        ...prev,
        ai_provider: result.ai_provider ?? provider,
        ai_protocol: result.ai_protocol ?? (!isCliProvider ? protocol : 'chat_completions'),
        ai_base_url: baseUrl,
        ai_model: result.ai_model ?? (isCliProvider ? activeCliModel : model),
        ai_openai_model: result.ai_openai_model ?? model,
        ai_reasoning_effort: result.ai_reasoning_effort ?? reasoningEffort,
        ai_codex_model: result.ai_codex_model ?? codexModel,
        ai_codex_command: result.ai_codex_command ?? (isCodexProvider ? CODEX_COMMAND : codexCommand),
        ai_codex_reasoning_effort: result.ai_codex_reasoning_effort ?? (isCodexProvider ? codexReasoningEffort : ''),
        ai_claude_model: result.ai_claude_model ?? claudeModel,
        ai_claude_command: result.ai_claude_command ?? CLAUDE_COMMAND,
        ai_gemini_model: result.ai_gemini_model ?? geminiModel,
        ai_gemini_command: result.ai_gemini_command ?? GEMINI_COMMAND,
        ai_configured: result.ai_configured ?? (isCliProvider || !!draftApiKey ? true : prev.ai_configured),
        ai_max_output_tokens: result.ai_max_output_tokens ?? toPositiveInt(maxOutputTokens),
        ai_context_window: result.ai_context_window ?? toPositiveInt(contextWindow),
        ai_round_checkpoint: result.ai_round_checkpoint ?? toIntAllowZero(roundCheckpoint),
        ...(draftApiKey ? {
          has_ai_key: true,
          ai_api_key_masked: `${draftApiKey.slice(0, 4)}......${draftApiKey.slice(-4)}`,
        } : {}),
      } : prev)
      qc.invalidateQueries({ queryKey: QK.settings })
      setTimeout(() => setSaved(false), 2000)
    },
  })

  const clear = useMutation({
    mutationFn: () => api.clearAiSettings(),
    onSuccess: () => {
      setConfirmClear(false)
      userEditedRef.current = false
      setProvider(OPENAI_COMPAT_PROVIDER)
      setSelectedPresetLabel(PRESETS[0].label)
      setProtocol('chat_completions')
      setBaseUrl('')
      setApiKey('')
      setModel('')
      setReasoningEffort(DEFAULT_REASONING_EFFORT)
      setCodexModel('')
      setCodexReasoningEffort('')
      setCodexCommand(CODEX_COMMAND)
      setClaudeModel('')
      setGeminiModel('')
      customDraft.current = { ...EMPTY_CUSTOM_DRAFT }
      setMaxOutputTokens('16384')
      setContextWindow('128000')
      setRoundCheckpoint('100')
      setTestResult(null)
      qc.setQueryData<SettingsState>(QK.settings, prev => prev ? {
        ...prev,
        ai_provider: OPENAI_COMPAT_PROVIDER,
        ai_protocol: 'chat_completions',
        ai_base_url: '',
        ai_model: '',
        ai_openai_model: '',
        ai_reasoning_effort: DEFAULT_REASONING_EFFORT,
        ai_codex_model: '',
        ai_codex_command: CODEX_COMMAND,
        ai_codex_reasoning_effort: '',
        ai_claude_model: '',
        ai_claude_command: CLAUDE_COMMAND,
        ai_gemini_model: '',
        ai_gemini_command: GEMINI_COMMAND,
        ai_max_output_tokens: 16384,
        ai_context_window: 128000,
        has_ai_key: false,
        ai_configured: false,
        ai_api_key_masked: '',
      } : prev)
      qc.invalidateQueries({ queryKey: QK.settings })
    },
  })

  const genRandomUa = () => {
    const major = 128 + Math.floor(Math.random() * 8)
    const platforms = [
      'Windows NT 10.0; Win64; x64',
      'Macintosh; Intel Mac OS X 10_15_7',
      'X11; Linux x86_64',
    ]
    const pf = platforms[Math.floor(Math.random() * platforms.length)]
    setUserAgent(`Mozilla/5.0 (${pf}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${major}.0.0.0 Safari/537.36`)
  }

  const handlePreset = (p: AiPreset) => {
    userEditedRef.current = true
    setSelectedPresetLabel(p.label)
    setTestResult(null)
    if (p.provider === CODEX_PROVIDER) {
      setProvider(CODEX_PROVIDER)
      setCodexModel(p.model)
      setCodexReasoningEffort(DEFAULT_CODEX_REASONING_EFFORT)
      setCodexCommand(CODEX_COMMAND)
      return
    }
    if (p.provider === CLAUDE_PROVIDER) {
      setProvider(CLAUDE_PROVIDER)
      return
    }
    if (p.provider === GEMINI_PROVIDER) {
      setProvider(GEMINI_PROVIDER)
      return
    }
    const nextDraft = p.custom ? customDraft.current : {
      provider: p.provider ?? OPENAI_COMPAT_PROVIDER,
      baseUrl: p.url,
      model: p.model,
      protocol: p.protocol,
    }
    if (apiOrigin(nextDraft.baseUrl) !== activeOrigin) setApiKey('')
    setProvider(nextDraft.provider)
    setBaseUrl(nextDraft.baseUrl)
    setModel(nextDraft.model)
    if (nextDraft.protocol) setProtocol(nextDraft.protocol)
  }

  const handleBaseUrlChange = (value: string) => {
    userEditedRef.current = true
    setBaseUrl(value)
    if (selectedPreset.custom) customDraft.current.baseUrl = value
  }

  const handleModelChange = (value: string) => {
    userEditedRef.current = true
    setModel(value)
    if (selectedPreset.custom) customDraft.current.model = value
  }

  const handleProtocolChange = (value: string) => {
    userEditedRef.current = true
    setProtocol(value)
    if (selectedPreset.custom) customDraft.current.protocol = value
  }

  const handleTest = async () => {
    setTesting(true)
    setTestResult(null)
    try {
      // 只探测当前表单值, 绝不保存 — 测试失败不能把坏配置写进已保存配置。
      const r = await api.testAiSettings(
        {
          provider,
          ...(isCliProvider ? {} : { base_url: baseUrl.trim(), protocol }),
          model: (isCliProvider ? activeCliModel : model).trim(),
          ...(draftApiKey ? { api_key: draftApiKey } : {}),
        },
        // 本地 CLI 探测是真实最小执行 (启动+一次生成), 默认 30s 会掐断
        isCliProvider ? { timeoutMs: 90_000 } : undefined,
      )
      setTestResult({
        ok: r.ok,
        msg: r.ok ? `连通成功 · ${r.model ?? provider}` : (r.error ?? '未知错误'),
      })
    } catch (e: any) {
      setTestResult({ ok: false, msg: String(e?.message ?? '测试失败') })
    } finally {
      setTesting(false)
    }
  }

  return (
    <div className="max-w-3xl">
      <AnchorWrap highlight={highlight} anchor="ai-connection">
      {/* 拆成多张卡 (与 数据源 页同构): 原先 7 个区块挤在一张卡里, 只靠细分割线
          区分, 视觉上是一堵「行墙」, 且各区块留白不一致。 */}
      <div className="space-y-4">
      {/* 面板页眉 (非卡片): 标题 / 当前状态 / 连接测试。
          这三者是在描述「当前配置处于什么状态」, 不是可编辑的配置项 ——
          套卡片会得到一个只有标题和一行字的空框, 且把本该属于「接口配置」
          的请求方式开关顶到了页面最上方。 */}
      <div className="flex items-start gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2.5">
            <Sparkles className="h-4 w-4 shrink-0 text-secondary" />
            <h2 className="text-sm font-medium text-foreground">AI 服务</h2>
          </div>
          <div className="mt-2 flex items-center gap-2">
            <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${configured ? 'bg-success' : 'bg-warning'}`} />
            <span className="min-w-0 truncate text-xs text-secondary">
              <span className="font-medium text-foreground">{configured ? '已配置' : '未配置'}</span>
              {' · '}
              {configured ? (
                savedCodexProvider
                  ? <><span className="font-mono">{s?.ai_codex_command ?? CODEX_COMMAND}</span> · <span className="font-mono">{codexModelLabel(s?.ai_model, s?.ai_codex_reasoning_effort)}</span></>
                  : savedClaudeProvider
                    ? <><span className="font-mono">{s?.ai_claude_command ?? CLAUDE_COMMAND}</span> · <span className="font-mono">{s?.ai_claude_model || '默认模型'}</span></>
                    : savedGeminiProvider
                      ? <><span className="font-mono">{s?.ai_gemini_command ?? GEMINI_COMMAND}</span> · <span className="font-mono">{s?.ai_gemini_model || '默认模型'}</span></>
                      : <><span className="font-mono">{s?.ai_model}</span><span className="text-muted"> · {s?.ai_api_key_masked}</span></>
              ) : (
                <span className="text-muted">{isCliProvider ? `使用本机 ${activeCliCommand} CLI, 无需填写 Key` : '填写下方参数并保存即可启用'}</span>
              )}
            </span>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2 pt-0.5">
          {testResult && (
            <span role="status" title="测试只验证当前表单, 不会保存配置; 通过后请点「保存配置」生效"
              className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] ${testResult.ok ? 'border-success/25 bg-success/[0.06] text-success' : 'border-danger/25 bg-danger/[0.06] text-danger'}`}>
              <span className={`h-1 w-1 rounded-full ${testResult.ok ? 'bg-success' : 'bg-danger'}`} />
              {testResult.ok ? testResult.msg : '测试失败'}
            </span>
          )}
          {(configured || canTest) && (
            <button onClick={handleTest} disabled={testing || !canTest}
              title="测试当前表单的连接, 不保存配置"
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs text-secondary transition-colors hover:bg-elevated hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 focus-visible:ring-offset-1 focus-visible:ring-offset-surface active:scale-[0.98] disabled:opacity-50">
              {testing ? <Loader2 className="h-3 w-3 animate-spin" /> : <Wifi className="h-3 w-3" />}
              {testing ? '测试中' : '测试'}
            </button>
          )}
        </div>
      </div>

      <section className="overflow-hidden rounded-card border border-border bg-surface">
        {/* 服务商 */}
        <div className="px-5 py-4">
          <SectionHeader label="服务商" />
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {PRESETS.map(p => {
              const active = selectedPreset?.label === p.label
              const Icon = p.icon
              return (
                <button key={p.label} type="button" onClick={() => handlePreset(p)} aria-pressed={active}
                  className={`group relative flex flex-col gap-1.5 rounded-lg border p-2.5 text-left transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 focus-visible:ring-offset-1 focus-visible:ring-offset-surface active:scale-[0.98] ${
                    active
                      ? 'border-accent/60 bg-accent/[0.09] shadow-[0_0_0_1px_rgba(59,130,246,0.12),0_0_12px_-3px_rgba(59,130,246,0.45)]'
                      : 'border-border/60 bg-base/40 hover:border-accent/30 hover:bg-base'
                  }`}>
                  {/* 同构卡片的选中状态用侧边竖标强化。 */}
                  <span aria-hidden="true"
                    className={`absolute left-0 top-1/2 h-5 w-[2px] -translate-y-1/2 rounded-r-full bg-accent transition-opacity duration-150 ${
                      active ? 'opacity-100' : 'opacity-0'
                    }`} />
                  <span className="flex items-center gap-2">
                    <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-md transition-colors ${
                      active ? 'bg-accent/20 text-accent' : 'bg-elevated/60 text-muted group-hover:text-secondary'
                    }`}>
                      <Icon className="h-3.5 w-3.5" />
                    </span>
                    <span className={`truncate text-xs font-medium ${active ? 'text-foreground' : 'text-secondary'}`}>{p.label}</span>
                  </span>
                  <span className="truncate font-mono text-[10px] text-muted">{presetMeta(p)}</span>
                </button>
              )
            })}
          </div>
          {selectedPreset && (
            <div className="mt-2.5 rounded-lg bg-base/40 px-3.5 py-2.5">
              <p className="text-[11px] leading-relaxed text-secondary">{selectedPreset.description}</p>
              {selectedPreset.website && (
                <a href={selectedPreset.website} target="_blank" rel="noreferrer"
                  className="mt-1.5 inline-flex items-center gap-1 text-[11px] text-muted transition-colors hover:text-accent">
                  {selectedPreset.websiteLabel}
                  <ExternalLink className="h-3 w-3" />
                </a>
              )}
            </div>
          )}
        </div>
      </section>

      <section className="overflow-hidden rounded-card border border-border bg-surface">
        {/* 接口配置 */}
        <div className="px-5 py-4">
          {/* 标题行: 左侧区段名, 右侧请求方式 (属于本区段内可编辑项, 与下方表单同组) */}
          <div className="mb-3 flex items-center gap-3">
            <SectionHeader label={isCliProvider ? '本地 CLI 配置' : '接口配置'} inline />
            {!isCliProvider && (
              <div className="ml-auto flex items-center rounded-full border border-border/40 bg-base/50 p-0.5"
                title="Chat Completions 兼容面最广; Responses 为 OpenAI 官方新协议, 仅官方及少数网关支持。不确定就保持默认。">
                {(['chat_completions', 'responses'] as const).map(p => (
                  <button key={p} type="button" onClick={() => handleProtocolChange(p)} aria-pressed={protocol === p}
                    className={`rounded-full px-2.5 py-1 font-mono text-[10px] leading-none transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 ${
                      protocol === p ? 'bg-accent/15 text-accent' : 'text-muted hover:text-secondary'
                    }`}>
                    {p === 'chat_completions' ? 'Chat Completions' : 'Responses'}
                  </button>
                ))}
              </div>
            )}
            {isCliProvider && (
              <span className="ml-auto inline-flex items-center gap-1.5 text-[10px] text-muted" title="Use local CLI adapter">
                <span className="rounded-full border border-border/40 bg-base/50 px-1.5 py-px font-mono">
                  {isCodexProvider ? 'codex exec' : `${activeCliCommand} -p`}
                </span>
                CLI
              </span>
            )}
          </div>
          <div className="space-y-4">
          {isCodexProvider ? (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Field label="CLI 命令" hint="固定使用默认 codex 命令, 由后端自动解析本机 Codex Desktop/CLI, 不支持自定义可执行路径。">
                <div className={`${INPUT_CLS} flex items-center text-muted/80 select-none`} aria-label="Codex CLI command">
                  {CODEX_COMMAND}
                </div>
              </Field>
              <Field
                label="模型 / 推理档"
                hint={selectedCodexModelOption.hint}
              >
                <select
                  value={codexModelSelectValue}
                  onChange={e => {
                    const value = e.target.value
                    const option = codexModelOptions.find(item => item.value === value) ?? CODEX_MODEL_OPTIONS[0]
                    setCodexModel(option.model)
                    setCodexReasoningEffort(option.effort)
                  }}
                  className={INPUT_CLS}
                >
                  {codexModelOptions.map(option => (
                    <option key={option.value || 'codex-local-default'} value={option.value}>{option.label}</option>
                  ))}
                </select>
              </Field>
            </div>
          ) : (isClaudeProvider || isGeminiProvider) ? (
            <div className="space-y-3">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field label="CLI 命令" hint={`固定使用默认 ${activeCliCommand} 命令, 由后端在隔离空目录自动解析, 不支持自定义可执行路径。`}>
                  <div className={`${INPUT_CLS} flex items-center text-muted/80 select-none`} aria-label={`${activeCliCommand} CLI command`}>
                    {activeCliCommand}
                  </div>
                </Field>
                <Field
                  label="模型（可选）"
                  hint={isClaudeProvider ? '留空跟随本机 Claude Code 默认模型。' : '留空跟随本机 Gemini CLI 默认模型。'}
                >
                  <input
                    type="text"
                    value={isClaudeProvider ? claudeModel : geminiModel}
                    onChange={e => {
                      userEditedRef.current = true
                      if (isClaudeProvider) setClaudeModel(e.target.value)
                      else setGeminiModel(e.target.value)
                    }}
                    placeholder={isClaudeProvider ? '留空跟随默认，例如 claude-sonnet-4-6' : '留空跟随默认，例如 gemini-2.5-pro'}
                    className={INPUT_CLS}
                  />
                </Field>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[10px] text-muted">快捷填入：</span>
                {(isClaudeProvider ? CLAUDE_MODEL_SUGGESTIONS : GEMINI_MODEL_SUGGESTIONS).map(m => {
                  const current = isClaudeProvider ? claudeModel : geminiModel
                  const active = current === m
                  return (
                    <button
                      key={m || 'default'}
                      type="button"
                      onClick={() => {
                        userEditedRef.current = true
                        if (isClaudeProvider) setClaudeModel(m)
                        else setGeminiModel(m)
                      }}
                      className={`rounded-full border px-2 py-0.5 font-mono text-[10px] transition-colors ${
                        active
                          ? 'border-accent/50 bg-accent/15 text-accent'
                          : 'border-border/50 bg-base/40 text-secondary hover:bg-elevated hover:text-foreground'
                      }`}
                    >
                      {m || '跟随本机默认'}
                    </button>
                  )
                })}
              </div>
            </div>
          ) : (
            <>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field label="API 地址">
                  <input type="text" value={baseUrl} onChange={e => handleBaseUrlChange(e.target.value)} placeholder="https://api.deepseek.com/v1" className={INPUT_CLS} />
                </Field>
                <Field label="模型">
                  <input type="text" value={model} onChange={e => handleModelChange(e.target.value)} placeholder="deepseek-chat" className={INPUT_CLS} />
                </Field>
              </div>

              {isOpenAIProvider && (
                <div className="max-w-[220px]">
                  <Field label="推理强度" hint="模型支持的推理档位 (如 high / xhigh); 非推理模型留空即可。">
                    <input type="text" value={reasoningEffort} onChange={e => setReasoningEffort(e.target.value)} placeholder={DEFAULT_REASONING_EFFORT} className={INPUT_CLS} />
                  </Field>
                </div>
              )}

              <Field label="API Key" hint={needsNewKey ? '切换 API 主机后，请填写该服务商的 API Key。' : undefined}>
                <div className="relative">
                  <input type={showKey ? 'text' : 'password'} value={apiKey} onChange={e => setApiKey(e.target.value)} placeholder={canReuseSavedKey ? `${s?.ai_api_key_masked} · 留空不修改` : 'sk-...'} className={`${INPUT_CLS} pr-9`} />
                  <button onClick={() => setShowKey(v => !v)} className="absolute right-2 top-1/2 -translate-y-1/2 text-muted/40 hover:text-muted" tabIndex={-1} aria-label={showKey ? '隐藏' : '显示'}>
                    {showKey ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                  </button>
                </div>
              </Field>

              <div className="flex items-center gap-2 border-t border-border/30 pt-3.5">
                <span className="text-xs font-medium text-secondary">自定义 User-Agent</span>
                <span className="text-[10px] text-muted">绕过 CDN/WAF 的 Bot 拦截</span>
                <div className="ml-auto"><Toggle checked={customUa} onChange={() => setCustomUa(v => !v)} /></div>
              </div>
              {customUa && (
                <div className="flex gap-2">
                  <input type="text" value={userAgent} onChange={e => setUserAgent(e.target.value)} placeholder="粘贴浏览器 User-Agent" className={`${INPUT_CLS} flex-1`} />
                  <button type="button" onClick={genRandomUa} title="随机生成浏览器 User-Agent" className="h-9 px-2.5 rounded-lg border border-border/50 text-xs text-secondary hover:text-accent hover:border-accent/30 transition-all flex items-center gap-1.5 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 active:scale-[0.98]">
                    <Shuffle className="h-3 w-3" /> 随机
                  </button>
                </div>
              )}
            </>
          )}
          </div>
        </div>
      </section>

      <section className="overflow-hidden rounded-card border border-border bg-surface">
        {/* 高级参数 (折叠) */}
        <div>
          <button type="button" onClick={() => setAdvancedOpen(v => !v)} aria-expanded={advancedOpen}
            className="flex w-full items-center gap-2 px-5 py-3.5 text-left transition-colors hover:bg-elevated/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent/60">
            <SectionHeader label="高级参数" inline />
            <ChevronDown className={`ml-auto h-3.5 w-3.5 text-muted transition-transform duration-200 ${advancedOpen ? 'rotate-180' : ''}`} />
          </button>
          {advancedOpen && (
            <div className="grid grid-cols-1 gap-4 px-5 pb-4 md:grid-cols-3">
              <Field label="输出上限 max_tokens" hint="任务请求会被钳制到此值; 默认 16384">
                <input type="number" min={1} value={maxOutputTokens} onChange={e => setMaxOutputTokens(e.target.value)} placeholder="16384" className={INPUT_CLS} />
              </Field>
              <Field label="上下文窗口 (输入上限)" hint="超出时报错提示调大; 默认 128000">
                <input type="number" min={1} value={contextWindow} onChange={e => setContextWindow(e.target.value)} placeholder="128000" className={INPUT_CLS} />
              </Field>
              <Field label="助手工具轮数检查点" hint="连续 N 轮未完成时询问; 0 = 不检查; 默认 100">
                <input type="number" min={0} value={roundCheckpoint} onChange={e => setRoundCheckpoint(e.target.value)} placeholder="100" className={INPUT_CLS} />
              </Field>
            </div>
          )}
        </div>
      </section>

      <AiRoutingSection open={routingOpen} onToggle={() => setRoutingOpen(v => !v)} />

      {/* 操作卡: 安全说明 + 保存/清空 + 配置文件入口。
          独立成卡让「保存」始终在视觉收尾处, 不必滚过长表单才找到。 */}
      <section className="overflow-hidden rounded-card border border-border bg-surface">
        <div className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center">
          <div className="flex min-w-0 items-start gap-2 sm:flex-1">
            <Shield className="mt-px h-3.5 w-3.5 shrink-0 text-muted/70" />
            <p className="text-[11px] leading-relaxed text-muted">
              {isCodexProvider
                ? 'Codex CLI 会复用本机已登录账户, 分析上下文将发送给 OpenAI/Codex。'
                : isClaudeProvider
                  ? 'Claude Code CLI 会复用本机已登录账户并禁用宿主工具, 分析上下文将发送给 Anthropic/Claude。'
                  : isGeminiProvider
                    ? 'Gemini CLI 会复用本机已登录账户或 GEMINI_API_KEY, 分析上下文将发送给 Google/Gemini。'
                    : 'API Key 仅保存在本机项目文件, 不会上传到任何服务器。'}
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">
            {testResult?.ok && (
              <span title="测试只验证当前表单, 不会保存配置; 通过后请点「保存配置」生效"
                className="inline-flex max-w-[280px] items-center gap-1.5 rounded-full border border-success/25 bg-success/[0.06] px-2 py-0.5 text-[10px] text-success">
                <span className="h-1 w-1 shrink-0 rounded-full bg-success" />
                <span className="min-w-0 truncate">{testResult.msg}</span>
              </span>
            )}
            {configured && (
              <button onClick={() => setConfirmClear(true)} disabled={clear.isPending} className="h-9 px-3.5 rounded-lg text-secondary hover:bg-danger/10 hover:text-danger text-sm flex items-center justify-center gap-1.5 disabled:opacity-50 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-danger/60 focus-visible:ring-offset-1 focus-visible:ring-offset-surface active:scale-[0.98]" title="Clear AI provider configuration">
                <Trash2 className="h-3.5 w-3.5" />
                清空
              </button>
            )}
            <button onClick={handleTest} disabled={testing || !canTest} className="h-9 px-3.5 rounded-lg text-secondary hover:bg-elevated hover:text-foreground text-sm flex items-center justify-center gap-1.5 disabled:opacity-50 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 focus-visible:ring-offset-1 focus-visible:ring-offset-surface active:scale-[0.98]" title="测试当前表单的连接, 不保存配置">
              {testing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wifi className="h-3.5 w-3.5" />}
              {testing ? '测试中' : '测试连接'}
            </button>
            <button onClick={() => save.mutate()} disabled={save.isPending || !canSave} className="h-9 px-5 rounded-lg bg-accent text-white text-sm font-medium flex items-center justify-center gap-2 hover:bg-accent/90 disabled:opacity-40 transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 focus-visible:ring-offset-1 focus-visible:ring-offset-surface active:scale-[0.98]">
              {save.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : saved ? <Check className="h-4 w-4" /> : <Save className="h-4 w-4" />}
              {save.isPending ? '保存中...' : saved ? '已保存' : '保存配置'}
            </button>
          </div>
        </div>

        {testResult && !testResult.ok && (
          <div role="alert" className="mx-5 mb-4 whitespace-pre-wrap rounded-lg bg-danger/10 px-3 py-2 text-sm leading-6 text-danger [overflow-wrap:anywhere]">
            {testResult.msg}
          </div>
        )}

        {/* 配置文件: Key 统一存放位置, 支持外部编辑后热加载 */}
        {s?.secrets_path && (
          <div className="border-t border-border/40 px-5 py-3" title="AI 与数据源 Key 统一存放在此文件; 外部编辑保存后点「重新加载」即生效, 无需重启。">
            <div className="flex items-center gap-2">
              <FileCog className="h-3.5 w-3.5 shrink-0 text-muted/70" />
              <span className="shrink-0 text-[11px] text-muted">配置文件</span>
              <code className="min-w-0 truncate rounded bg-base/70 px-1.5 py-0.5 font-mono text-[11px] text-secondary" title={s.secrets_path}>
                {s.secrets_path}
              </code>
              <span className="ml-auto flex shrink-0 items-center gap-1">
                <button type="button" onClick={copySecretsPath}
                  className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] text-muted transition-colors hover:bg-elevated hover:text-secondary">
                  {pathCopied ? <Check className="h-3 w-3 text-success" /> : null}
                  {pathCopied ? '已复制' : '复制路径'}
                </button>
                <button type="button" onClick={reloadFromFile} disabled={settings.isFetching}
                  className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] text-muted transition-colors hover:bg-elevated hover:text-secondary disabled:opacity-50">
                  {reloaded ? <Check className="h-3 w-3 text-success" /> : <RefreshCw className={`h-3 w-3 ${settings.isFetching ? 'animate-spin' : ''}`} />}
                  {reloaded ? '已同步' : '重新加载'}
                </button>
              </span>
            </div>
            <p className="mt-1.5 pl-[22px] text-[10px] leading-relaxed text-muted/80">
              可直接用编辑器修改本文件, 保存后点「重新加载」同步; 所有 AI 与数据源 Key 均在此统一管理。
            </p>
          </div>
        )}
      </section>
      </div>
      </AnchorWrap>

      {confirmClear && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setConfirmClear(false)} />
          <div className="relative w-[90vw] max-w-[380px] rounded-card border border-border bg-base shadow-2xl p-6">
            <h3 className="text-sm font-medium text-foreground mb-2">清空 AI 配置</h3>
            <p className="text-xs text-secondary mb-5 leading-relaxed">
              这会清空已保存的 provider、API Key、API 地址、模型和 Codex CLI 命令。之后可以重新配置。
            </p>
            <div className="flex items-center justify-end gap-2">
              <button onClick={() => setConfirmClear(false)} className="px-3 py-1.5 rounded-btn bg-elevated text-secondary hover:bg-elevated/80 text-sm transition-colors">
                取消
              </button>
              <button onClick={() => clear.mutate()} disabled={clear.isPending} className="px-3 py-1.5 rounded-btn bg-danger/15 text-danger hover:bg-danger/25 text-sm font-medium transition-colors disabled:opacity-50">
                {clear.isPending ? '清空中...' : '确认'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

// ===== 分区小标题 =====

function SectionHeader({ label, inline }: { label: string; inline?: boolean }) {
  return (
    <div className={`${inline ? '' : 'mb-3'} text-[10px] font-medium uppercase tracking-[0.14em] text-muted`}>
      {label}
    </div>
  )
}

// ===== 表单字段(统一 label + 输入框样式) =====

function Field({ label, hint, inline, children }: {
  label: string
  hint?: string
  inline?: boolean
  children: React.ReactNode
}) {
  if (inline) {
    return (
      <div className="flex items-center justify-between gap-3">
        <div>
          <div className="text-[10px] font-medium text-muted">{label}</div>
          {hint && <div className="text-[10px] text-muted/70 mt-0.5">{hint}</div>}
        </div>
        {children}
      </div>
    )
  }
  return (
    <div className="space-y-1.5">
      <div className="text-[10px] font-medium tracking-wide text-muted">{label}</div>
      {children}
      {hint && <div className="text-[10px] text-muted/80">{hint}</div>}
    </div>
  )
}

// ===== 开关 =====

const ROUTING_META: Array<{ key: 'fast' | 'reasoning' | 'coding_agent'; label: string; desc: string }> = [
  { key: 'fast', label: '快速档 (fast)', desc: '摘要、追问、复盘草稿、概念轮动等低延迟任务' },
  { key: 'reasoning', label: '强推理档 (reasoning)', desc: '交割单诊断、策略生成/修复、A/B 复核、个股深度分析、策略衰减归因' },
  { key: 'coding_agent', label: '编码代理档 (coding_agent)', desc: '多轮策略迭代与本地 CLI Agent 协同任务' },
]

function AiRoutingSection({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  const qc = useQueryClient()
  const routingQ = useQuery({
    queryKey: QK.aiRouting,
    queryFn: () => api.aiRoutingGet(),
    enabled: open,
  })
  const [draft, setDraft] = useState<Record<'fast' | 'reasoning' | 'coding_agent', AiRoutingProfileInput>>({
    fast: { enabled: false, provider: OPENAI_COMPAT_PROVIDER, base_url: '', model: '', protocol: 'chat_completions' },
    reasoning: { enabled: false, provider: OPENAI_COMPAT_PROVIDER, base_url: '', model: '', protocol: 'chat_completions' },
    coding_agent: { enabled: false, provider: CODEX_PROVIDER, base_url: '', model: '', protocol: 'chat_completions' },
  })
  const [routingSaved, setRoutingSaved] = useState(false)

  useEffect(() => {
    if (!routingQ.data?.profiles) return
    const p = routingQ.data.profiles
    setDraft({
      fast: { enabled: p.fast.enabled, provider: p.fast.provider, base_url: p.fast.base_url, model: p.fast.model, protocol: p.fast.protocol },
      reasoning: { enabled: p.reasoning.enabled, provider: p.reasoning.provider, base_url: p.reasoning.base_url, model: p.reasoning.model, protocol: p.reasoning.protocol },
      coding_agent: { enabled: p.coding_agent.enabled, provider: p.coding_agent.provider, base_url: p.coding_agent.base_url, model: p.coding_agent.model, protocol: p.coding_agent.protocol },
    })
  }, [routingQ.data])

  const saveM = useMutation({
    mutationFn: () => api.aiRoutingSave(draft),
    onSuccess: (res) => {
      qc.setQueryData(QK.aiRouting, res)
      setRoutingSaved(true)
      window.setTimeout(() => setRoutingSaved(false), 2000)
    },
  })

  const usage = routingQ.data?.usage_7d
  const isCli = (p: string) => p === CODEX_PROVIDER || p === CLAUDE_PROVIDER || p === GEMINI_PROVIDER

  return (
    <section className="overflow-hidden rounded-card border border-border bg-surface">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-center gap-2 px-5 py-3.5 text-left transition-colors hover:bg-elevated/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent/60"
      >
        <SectionHeader label="按场景路由与调用统计（可选）" inline />
        <ChevronDown className={`ml-auto h-3.5 w-3.5 text-muted transition-transform duration-200 ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <div className="space-y-4 border-t border-border/30 px-5 py-4">
          {usage && (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div className="rounded-lg border border-border/60 bg-base/40 px-3 py-2">
                <div className="text-[10px] text-muted">近 7 天调用</div>
                <div className="mt-0.5 font-mono text-sm font-semibold text-foreground">{usage.total_calls}</div>
              </div>
              <div className="rounded-lg border border-border/60 bg-base/40 px-3 py-2">
                <div className="text-[10px] text-muted">成功率</div>
                <div className="mt-0.5 font-mono text-sm font-semibold text-foreground">
                  {usage.success_rate_pct != null ? `${usage.success_rate_pct}%` : '—'}
                </div>
              </div>
              <div className="rounded-lg border border-border/60 bg-base/40 px-3 py-2">
                <div className="text-[10px] text-muted">平均耗时</div>
                <div className="mt-0.5 font-mono text-sm font-semibold text-foreground">
                  {usage.avg_elapsed_ms != null ? `${(usage.avg_elapsed_ms / 1000).toFixed(1)}s` : '—'}
                </div>
              </div>
              <div className="rounded-lg border border-border/60 bg-base/40 px-3 py-2">
                <div className="text-[10px] text-muted">估算 Token (入/出)</div>
                <div className="mt-0.5 font-mono text-xs font-semibold text-foreground">
                  {usage.total_est_input_tokens} / {usage.total_est_output_tokens}
                </div>
              </div>
            </div>
          )}

          <div className="space-y-3">
            {ROUTING_META.map(meta => {
              const item = draft[meta.key]
              const savedMasked = routingQ.data?.profiles?.[meta.key]?.api_key_masked
              return (
                <div key={meta.key} className="space-y-2.5 rounded-lg border border-border/60 bg-base/30 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <div className="text-xs font-medium text-foreground">{meta.label}</div>
                      <div className="text-[10px] text-muted">{meta.desc}</div>
                    </div>
                    <Toggle
                      checked={item.enabled}
                      onChange={() => setDraft(prev => ({ ...prev, [meta.key]: { ...prev[meta.key], enabled: !prev[meta.key].enabled } }))}
                    />
                  </div>
                  {item.enabled && (
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <select
                        value={item.provider}
                        onChange={e => setDraft(prev => ({ ...prev, [meta.key]: { ...prev[meta.key], provider: e.target.value } }))}
                        className={INPUT_CLS}
                      >
                        <option value={OPENAI_COMPAT_PROVIDER}>OpenAI 兼容 API</option>
                        <option value={OPENAI_PROVIDER}>OpenAI 官方</option>
                        <option value={CODEX_PROVIDER}>Codex CLI</option>
                        <option value={CLAUDE_PROVIDER}>Claude Code CLI</option>
                        <option value={GEMINI_PROVIDER}>Gemini CLI</option>
                      </select>
                      <input
                        type="text"
                        value={item.model ?? ''}
                        onChange={e => setDraft(prev => ({ ...prev, [meta.key]: { ...prev[meta.key], model: e.target.value } }))}
                        placeholder={isCli(item.provider) ? '留空跟随 CLI 默认' : '模型名'}
                        className={INPUT_CLS}
                      />
                      {!isCli(item.provider) && (
                        <>
                          <input
                            type="text"
                            value={item.base_url ?? ''}
                            onChange={e => setDraft(prev => ({ ...prev, [meta.key]: { ...prev[meta.key], base_url: e.target.value } }))}
                            placeholder="https://api.example.com/v1"
                            className={INPUT_CLS}
                          />
                          <input
                            type="password"
                            value={item.api_key ?? ''}
                            onChange={e => setDraft(prev => ({ ...prev, [meta.key]: { ...prev[meta.key], api_key: e.target.value } }))}
                            placeholder={savedMasked ? `${savedMasked} · 留空不修改` : 'sk-...'}
                            className={INPUT_CLS}
                          />
                        </>
                      )}
                    </div>
                  )}
                </div>
              )
            })}
          </div>

          <div className="flex items-center justify-between gap-2">
            <span className="text-[10px] text-muted">未启用或留空的档位将自动回退到上方全局 AI 配置。</span>
            <button
              type="button"
              onClick={() => saveM.mutate()}
              disabled={saveM.isPending}
              className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg bg-accent px-3.5 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-50"
            >
              {saveM.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : routingSaved ? <Check className="h-3.5 w-3.5" /> : <Save className="h-3.5 w-3.5" />}
              {saveM.isPending ? '保存中…' : routingSaved ? '已保存' : '保存路由配置'}
            </button>
          </div>
        </div>
      )}
    </section>
  )
}

function Toggle({ checked, onChange }: { checked: boolean; onChange: () => void }) {
  return (
    <button
      type="button"
      onClick={onChange}
      className={`relative inline-flex h-5 w-9 items-center rounded-full border shrink-0 transition-colors duration-200 ${checked ? 'border-transparent bg-accent' : 'border-border bg-elevated'}`}
      aria-pressed={checked}
    >
      <span className={`inline-block h-3.5 w-3.5 rounded-full bg-white shadow-sm transition-transform duration-200 ${checked ? 'translate-x-[18px]' : 'translate-x-[3px]'}`} />
    </button>
  )
}
