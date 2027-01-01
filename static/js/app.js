/* ============================================================
   JARVIS AI — app.js (frontend sem build e sem dependências)
   Criado por Daniel. Nenhuma chave de API vive aqui: todas as
   chamadas aos provedores passam pelo backend /api/*.
   ============================================================ */
(() => {
  'use strict';

  // ------------------------------------------------------------------ atalhos
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const STORE = {
    model: 'jarvis.model', voice: 'jarvis.voice', rate: 'jarvis.rate',
    autoRead: 'jarvis.autoread', conv: 'jarvis.conversation', view: 'jarvis.view',
  };
  const VIEW_META = {
    chat: { eyebrow: 'Central de comando', title: 'Chat' },
    images: { eyebrow: 'Estúdio visual', title: 'Imagens' },
    videos: { eyebrow: 'Estúdio de vídeo', title: 'Vídeos' },
    support: { eyebrow: 'Ajuda e contato', title: 'Suporte' },
  };
  const FALLBACK_LIMITS = {
    max_input_chars: 6000, max_image_prompt_chars: 800, max_video_prompt_chars: 1000, rate_limit_per_minute: 12,
    daily_requests_per_user: 120, daily_requests_global: 600, daily_image_requests_per_user: 15,
    daily_image_requests_global: 60, image_rate_limit_per_minute: 6, daily_video_requests_per_user: 3,
    daily_video_requests_global: 3, video_rate_limit_per_minute: 2, daily_support_per_hour: 3,
    max_upload_bytes: 5 * 1024 * 1024,
  };
  const ACCEPTED_IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp'];
  const DEFAULT_VISION_PROMPT = 'Analise a imagem e descreva o que você vê.';
  const SUPPORT_ISSUES_URL = 'https://github.com/marulumetemp-lang/jarvis-ai/issues/new/choose';
  const AUTH_ERROR_MESSAGES = {
    access_denied: 'Você cancelou o login com o Google. Tente novamente quando quiser.',
    invalid_state: 'O tempo para entrar com o Google expirou. Tente novamente.',
    google_error: 'Não foi possível concluir o login com o Google. Tente novamente.',
    google_not_configured: 'O login com Google ainda não está configurado neste servidor.',
  };

  const store = {
    get(key, fallback = null) {
      try { const v = window.localStorage.getItem(key); return v === null ? fallback : v; } catch (_) { return fallback; }
    },
    set(key, value) { try { window.localStorage.setItem(key, String(value)); } catch (_) { /* armazenamento indisponível */ } },
    remove(key) { try { window.localStorage.removeItem(key); } catch (_) { /* ignorar */ } },
  };

  const state = {
    auth: {
      required: false, authenticated: false, local_mode: false, open_access: false,
      google_login: false, google_login_required: false, account: null,
    },
    entered: false,
    status: null,
    models: { chat: [], image: [], primary: null },
    selectedModel: null,
    conversationId: null,
    messages: [],
    conversations: [],
    sending: false,
    failedText: null,
    upload: null,
    uploading: false,
    uploadPreviewUrl: null,
    pendingUploadName: '',
    pendingUploadSize: 0,
    typingBase: 'JARVIS está pensando…',
    generatingImage: false,
    images: [],
    lastImage: null,
    generatingVideo: false,
    videos: [],
    lastVideo: null,
    activeVideoId: null,
    videoPollToken: 0,
    videoPollTimer: null,
    videoPollFailures: 0,
    videoPollStartedAt: 0,
    videoProcessingTimer: null,
    videoProcessingStart: 0,
    videoStory: null,
    videoStoryMode: 'new',
    videoStoryOwnerKey: '',
    videoStorySaved: 'ok',
    videoSubmission: null,
    clodKey: '',
    clodKeyOwnerKey: '',
    clodOpen: false,
    clodSaving: false,
    clodNotice: null,
    // Dia UTC em que o CLōD informou que a cota grátis da conta conectada acabou ('' = não).
    clodExhausted: '',
    clodExhaustedOwnerKey: '',
    // Dia UTC em que o CLōD recusou a cota grátis do servidor (sem chave própria conectada).
    serverExhausted: '',
    serverExhaustedOwnerKey: '',
    view: 'chat',
    typingTimer: null,
    typingSlowTimer: null,
    processingTimer: null,
    processingStart: 0,
    statusTimer: null,
    bootstrapped: false,
    voice: {
      synth: null, supported: false, voices: [], voiceURI: '', rate: 1.0, autoRead: false,
      speaking: false, speakingMsgId: null, chunks: [], chunkIndex: 0, cancelSpeak: false,
    },
    stt: { supported: false, recognition: null, active: false, baseText: '', finalText: '', interimText: '' },
  };

  const limits = () => Object.assign({}, FALLBACK_LIMITS, (state.status && state.status.limits) || {});

  // ------------------------------------------------------------------ utilidades DOM
  function icon(name, extraClass = '') {
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', ('icon ' + extraClass).trim());
    svg.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS(SVG_NS, 'use');
    use.setAttribute('href', '#i-' + name);
    svg.appendChild(use);
    return svg;
  }

  function make(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
    ));
  }

  function formatNumber(n) {
    const num = Number(n);
    if (!Number.isFinite(num)) return '0';
    return num.toLocaleString('pt-BR');
  }

  function formatBytes(n) {
    const num = Number(n);
    if (!Number.isFinite(num) || num <= 0) return '';
    if (num < 1024) return num + ' B';
    if (num < 1024 * 1024) return (num / 1024).toFixed(1).replace('.', ',') + ' KB';
    return (num / (1024 * 1024)).toFixed(2).replace('.', ',') + ' MB';
  }

  function formatMs(ms) {
    const num = Number(ms);
    if (!Number.isFinite(num) || num < 0) return '';
    if (num < 1000) return Math.round(num) + ' ms';
    return (num / 1000).toFixed(1).replace('.', ',') + ' s';
  }

  function formatDuration(seconds) {
    const s = Math.max(0, Math.ceil(Number(seconds) || 0));
    if (s < 60) return s + 's';
    const m = Math.floor(s / 60);
    if (m < 60) return m + 'min ' + (s % 60) + 's';
    const h = Math.floor(m / 60);
    return h + 'h ' + (m % 60) + 'min';
  }

  function formatWhen(ts) {
    if (!ts) return '';
    const d = new Date(Number(ts) * 1000);
    if (Number.isNaN(d.getTime())) return '';
    const now = new Date();
    const sameDay = d.toDateString() === now.toDateString();
    try {
      if (sameDay) return d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
      return d.toLocaleDateString('pt-BR', { day: '2-digit', month: 'short' });
    } catch (_) { return d.toLocaleDateString(); }
  }

  function formatDateTime(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    try {
      return d.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
    } catch (_) { return ''; }
  }

  function providerLabel(name) {
    const map = { gemini: 'Google Gemini', openai: 'OpenAI', groq: 'Groq', openrouter: 'OpenRouter', deepseek: 'DeepSeek', custom: 'Provedor personalizado', pollinations: 'Pollinations (gratuito)', clod: 'CLōD' };
    if (!name) return '';
    if (map[name]) return map[name];
    const p = state.status && state.status.providers ? state.status.providers.find((x) => x.name === name) : null;
    return (p && p.display_name) || name;
  }

  function primaryModel() {
    if (state.models.primary) return state.models.primary;
    const first = state.models.chat && state.models.chat[0];
    return first ? { provider: first.provider, model: first.model } : null;
  }

  function friendlyError(err) {
    const msg = (err && err.message) ? String(err.message) : 'Ocorreu um erro inesperado. Tente novamente.';
    return msg;
  }

  // ------------------------------------------------------------------ Markdown seguro
  function renderInline(text) {
    let s = escapeHtml(text);
    const codes = [];
    s = s.replace(/`([^`\n]+)`/g, (_m, c) => {
      codes.push(c);
      return '\u0000C' + (codes.length - 1) + '\u0000';
    });
    s = s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, (_m, label, url) => (
      '<a href="' + url.replace(/"/g, '&quot;') + '" target="_blank" rel="noopener noreferrer">' + label + '</a>'
    ));
    s = s.replace(/(^|[\s(])(https?:\/\/[^\s<>"')]+)/g, (_m, pre, url) => (
      pre + '<a href="' + url.replace(/"/g, '&quot;') + '" target="_blank" rel="noopener noreferrer">' + url + '</a>'
    ));
    s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/__([^_\n]+)__/g, '<strong>$1</strong>');
    s = s.replace(/~~([^~\n]+)~~/g, '<del>$1</del>');
    s = s.replace(/(^|[\s(])\*([^*\n]+)\*(?=$|[\s).,!?:;])/g, '$1<em>$2</em>');
    s = s.replace(/\u0000C(\d+)\u0000/g, (_m, i) => '<code>' + codes[Number(i)] + '</code>');
    return s;
  }

  function splitFences(text) {
    const out = [];
    const lines = String(text).replace(/\r\n?/g, '\n').split('\n');
    let buf = [];
    let inCode = false;
    let lang = '';
    for (const line of lines) {
      const m = /^```([\w+#.-]*)\s*$/.exec(line.trim());
      if (m) {
        if (!inCode) {
          if (buf.length) { out.push({ type: 'md', text: buf.join('\n') }); buf = []; }
          inCode = true;
          lang = m[1] || '';
        } else {
          out.push({ type: 'code', lang, code: buf.join('\n') });
          buf = [];
          inCode = false;
          lang = '';
        }
      } else {
        buf.push(line);
      }
    }
    if (buf.length) out.push(inCode ? { type: 'code', lang, code: buf.join('\n') } : { type: 'md', text: buf.join('\n') });
    return out;
  }

  function renderMarkdownBlocks(text) {
    const lines = text.split('\n');
    const html = [];
    let i = 0;
    const isBlank = (l) => !l.trim();
    const isBlockStart = (l) => (
      /^#{1,4}\s+/.test(l) || /^\s*>\s?/.test(l) || /^\s*[-*+]\s+/.test(l) ||
      /^\s*\d+[.)]\s+/.test(l) || /^\s*([-*_])(\s*\1){2,}\s*$/.test(l)
    );
    while (i < lines.length) {
      const line = lines[i];
      if (isBlank(line)) { i++; continue; }
      const hm = /^(#{1,4})\s+(.*)$/.exec(line);
      if (hm) {
        const lvl = hm[1].length;
        html.push('<h' + lvl + '>' + renderInline(hm[2].trim()) + '</h' + lvl + '>');
        i++; continue;
      }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { html.push('<hr>'); i++; continue; }
      if (/^\s*>\s?/.test(line)) {
        const quote = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) { quote.push(renderInline(lines[i].replace(/^\s*>\s?/, ''))); i++; }
        html.push('<blockquote>' + quote.join('<br>') + '</blockquote>');
        continue;
      }
      if (/^\s*[-*+]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) { items.push('<li>' + renderInline(lines[i].replace(/^\s*[-*+]\s+/, '')) + '</li>'); i++; }
        html.push('<ul>' + items.join('') + '</ul>');
        continue;
      }
      if (/^\s*\d+[.)]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) { items.push('<li>' + renderInline(lines[i].replace(/^\s*\d+[.)]\s+/, '')) + '</li>'); i++; }
        html.push('<ol>' + items.join('') + '</ol>');
        continue;
      }
      if (line.includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(lines[i + 1])) {
        const splitRow = (row) => row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
        const headers = splitRow(line);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].includes('|') && lines[i].trim()) { rows.push(splitRow(lines[i])); i++; }
        html.push(
          '<table><thead><tr>' + headers.map((h) => '<th>' + renderInline(h) + '</th>').join('') + '</tr></thead><tbody>' +
          rows.map((r) => '<tr>' + r.map((c) => '<td>' + renderInline(c) + '</td>').join('') + '</tr>').join('') +
          '</tbody></table>'
        );
        continue;
      }
      const para = [line];
      i++;
      while (i < lines.length && !isBlank(lines[i]) && !isBlockStart(lines[i])) { para.push(lines[i]); i++; }
      html.push('<p>' + para.map(renderInline).join('<br>') + '</p>');
    }
    return html.join('');
  }

  function renderMarkdown(source) {
    const parts = splitFences(String(source == null ? '' : source));
    return parts.map((part) => {
      if (part.type === 'code') {
        const langAttr = part.lang ? ' data-lang="' + escapeHtml(part.lang) + '"' : '';
        return '<pre' + langAttr + '><code>' + escapeHtml(part.code) + '</code></pre>';
      }
      return renderMarkdownBlocks(part.text);
    }).join('');
  }

  function plainFromMarkdown(source) {
    return String(source == null ? '' : source)
      .replace(/```[\w+#.-]*\n?/g, ' ')
      .replace(/`([^`]+)`/g, '$1')
      .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
      .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
      .replace(/https?:\/\/\S+/g, ' link ')
      .replace(/^\s{0,3}#{1,6}\s+/gm, '')
      .replace(/^\s*>\s?/gm, '')
      .replace(/^\s*[-*+]\s+/gm, '')
      .replace(/^\s*\d+[.)]\s+/gm, '')
      .replace(/[*_~]/g, '')
      .replace(/\s+/g, ' ')
      .trim();
  }

  // ------------------------------------------------------------------ Autenticação (Google / código)
  function normalizeAccount(account) {
    if (!account || typeof account !== 'object' || !account.email) return null;
    return { name: String(account.name || ''), email: String(account.email) };
  }

  function authFromPayload(data) {
    const src = data && typeof data === 'object' ? data : {};
    return {
      required: !!src.required,
      authenticated: !!src.authenticated,
      local_mode: !!src.local_mode,
      open_access: !!src.open_access,
      google_login: !!(src.google_login || src.google_configured),
      google_login_required: !!src.google_login_required,
      account: normalizeAccount(src.account),
    };
  }

  function accountInitials(account) {
    const source = (account && (account.name || account.email)) || 'G';
    const parts = String(source).trim().split(/[\s.@_-]+/).filter(Boolean);
    const letters = parts.slice(0, 2).map((p) => p.charAt(0)).join('') || 'G';
    return letters.toUpperCase();
  }

  function takeAuthErrorFromUrl() {
    try {
      const url = new URL(window.location.href);
      const code = url.searchParams.get('auth_error');
      if (!code) return '';
      url.searchParams.delete('auth_error');
      const clean = url.pathname + (url.search ? url.search : '') + (url.hash || '');
      window.history.replaceState({}, '', clean);
      return code;
    } catch (_) { return ''; }
  }

  // ------------------------------------------------------------------ API
  function handleUnauthorized() {
    if (!state.auth.required) return;
    state.auth.authenticated = false;
    state.auth.account = null;
    stopSpeaking();
    stopListening(true);
    stopVideoPolling();
    stopVideoProcessingUI();
    state.generatingVideo = false;
    // A chave CLōD continua salva no navegador (por conta), mas sai da memória desta sessão.
    forgetClodConnection();
    showGate({
      message: state.auth.google_login_required
        ? 'Sua sessão expirou. Entre novamente com o Google para continuar.'
        : 'Sua sessão expirou. Informe o código de acesso novamente.',
    });
  }

  async function api(path, { method = 'GET', body = null, timeout = 30000, signal = null, headers = null } = {}) {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeout);
    let relay = null;
    if (signal) {
      if (signal.aborted) controller.abort();
      else { relay = () => controller.abort(); signal.addEventListener('abort', relay, { once: true }); }
    }
    try {
      const finalHeaders = {};
      if (body !== null) finalHeaders['Content-Type'] = 'application/json';
      if (headers) Object.assign(finalHeaders, headers);
      const res = await fetch(path, {
        method,
        credentials: 'same-origin',
        headers: finalHeaders,
        body: body !== null ? JSON.stringify(body) : undefined,
        signal: controller.signal,
      });
      let data = null;
      const ct = res.headers.get('content-type') || '';
      if (ct.includes('application/json')) {
        try { data = await res.json(); } catch (_) { data = null; }
      }
      if (!res.ok) {
        const info = (data && data.error) || {};
        const err = new Error(info.message || ('Falha na requisição (HTTP ' + res.status + ').'));
        err.status = res.status;
        err.code = info.code || 'http_error';
        err.retryAfter = info.retry_after != null ? info.retry_after : null;
        err.details = info.details || null;
        if (res.status === 401 && !path.startsWith('/api/auth/')) handleUnauthorized();
        throw err;
      }
      return data;
    } catch (e) {
      if (e && e.name === 'AbortError') {
        const err = new Error('Tempo esgotado: o servidor demorou para responder. Tente novamente.');
        err.status = 0; err.code = 'timeout';
        throw err;
      }
      if (e && e.name === 'TypeError') {
        const err = new Error('Não foi possível conectar ao servidor. Verifique sua conexão e tente novamente.');
        err.status = 0; err.code = 'network';
        throw err;
      }
      throw e;
    } finally {
      window.clearTimeout(timer);
      if (signal && relay) signal.removeEventListener('abort', relay);
    }
  }

  // ------------------------------------------------------------------ Toasts
  function toast(message, type = 'ok', duration = 3800) {
    const box = $('#toasts');
    if (!box) return;
    const node = make('div', 'toast ' + (type === 'err' ? 'is-err' : 'is-ok'));
    node.setAttribute('role', type === 'err' ? 'alert' : 'status');
    node.appendChild(icon(type === 'err' ? 'alert' : 'check'));
    node.appendChild(make('span', '', message));
    box.appendChild(node);
    const remove = () => { if (node.parentNode) node.parentNode.removeChild(node); };
    window.setTimeout(remove, Math.max(1800, duration));
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (_) { /* tenta o método alternativo */ }
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.className = 'sr-only';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch (_) { return false; }
  }

  // ------------------------------------------------------------------ Gate de acesso
  function showGate({ message = '', locked = false, title = '', text = '' } = {}) {
    state.entered = false;
    const gate = $('#gate');
    const form = $('#gateForm');
    const alert = $('#gateAlert');
    const googleBox = $('#gateGoogle');
    const divider = $('#gateDivider');
    const eyebrow = $('#gateEyebrow');
    if (!gate) return;
    gate.hidden = false;
    const googleMode = !!state.auth.google_login_required;
    const googleConfigured = !!state.auth.google_login;
    if (locked) {
      if (title) $('#gateTitle').textContent = title;
      if (text) $('#gateText').textContent = text;
      if (googleBox) googleBox.hidden = true;
      if (divider) divider.hidden = true;
      form.hidden = true;
      alert.hidden = true;
      return;
    }
    if (eyebrow) eyebrow.textContent = googleMode ? 'Acesso com Google' : 'Acesso restrito';
    $('#gateTitle').textContent = title || (googleMode ? 'Entre com sua conta do Google' : 'Entre com o código de acesso');
    $('#gateText').textContent = text || (googleMode
      ? 'Use sua conta do Google para entrar ou criar sua conta no JARVIS AI. É grátis e leva só alguns segundos.'
      : 'Este assistente é protegido. Informe o código definido pelo proprietário para continuar.');
    if (googleBox) googleBox.hidden = !googleConfigured;
    if (divider) divider.hidden = !(googleConfigured && !googleMode);
    form.hidden = googleMode;
    if (message) {
      alert.textContent = message;
      alert.className = 'support-alert';
      alert.hidden = false;
    } else {
      alert.hidden = true;
    }
    if (!googleMode) {
      window.setTimeout(() => { try { $('#gateCode').focus(); } catch (_) { /* ignorar */ } }, 80);
    }
  }

  function hideGate() {
    const gate = $('#gate');
    if (gate) gate.hidden = true;
    const code = $('#gateCode');
    if (code) code.value = '';
  }

  function setButtonLoading(btn, labelEl, loading, loadingText) {
    if (!btn) return;
    btn.disabled = !!loading;
    if (labelEl) {
      if (!labelEl.dataset.idle) labelEl.dataset.idle = labelEl.textContent;
      labelEl.textContent = loading ? (loadingText || 'Aguarde…') : labelEl.dataset.idle;
    }
  }

  async function submitGate(evt) {
    evt.preventDefault();
    const input = $('#gateCode');
    const alert = $('#gateAlert');
    const btn = $('#gateSubmit');
    const label = $('#gateSubmitLabel');
    const code = (input.value || '').trim();
    if (!code) {
      alert.textContent = 'Informe o código de acesso.';
      alert.className = 'support-alert';
      alert.hidden = false;
      input.focus();
      return;
    }
    alert.hidden = true;
    setButtonLoading(btn, label, true, 'Verificando…');
    try {
      const res = await api('/api/auth/login', { method: 'POST', body: { code }, timeout: 20000 });
      state.auth = authFromPayload(res);
      state.auth.authenticated = true;
      input.value = '';
      await enterApp(true);
    } catch (err) {
      alert.textContent = friendlyError(err);
      alert.className = 'support-alert';
      alert.hidden = false;
      input.select();
    } finally {
      setButtonLoading(btn, label, false);
    }
  }

  async function enterApp(force = false) {
    if (state.entered && !force) return;
    state.entered = true;
    hideGate();
    stopSpeaking();
    stopListening(true);
    try {
      await Promise.all([loadModels(), loadStatus(), loadConversations()]);
      loadClodConnection();
      loadVideoStory();
      await Promise.all([loadImages(), loadVideos(), restoreConversation()]);
      startStatusPolling();
    } catch (err) {
      if (err && err.status === 401) return;
      toast('Alguns dados não puderam ser carregados: ' + friendlyError(err), 'err', 5000);
    }
  }

  async function logout() {
    let res = null;
    try { res = await api('/api/auth/logout', { method: 'POST', timeout: 15000 }); } catch (_) { /* ignorar */ }
    stopSpeaking();
    stopListening(true);
    stopStatusPolling();
    stopVideoPolling();
    stopVideoProcessingUI();
    resetVideoPlayer();
    if (state.typingTimer) window.clearInterval(state.typingTimer);
    state.sending = false;
    state.generatingImage = false;
    state.generatingVideo = false;
    state.conversations = [];
    state.images = [];
    state.videos = [];
    state.messages = [];
    state.conversationId = null;
    state.lastImage = null;
    state.lastVideo = null;
    state.failedText = null;
    state.videoStory = null;
    state.videoStoryMode = 'new';
    state.videoStoryOwnerKey = '';
    state.videoStorySaved = 'ok';
    state.videoSubmission = null;
    // A chave CLōD sai da memória, mas permanece salva no navegador para a mesma conta.
    forgetClodConnection();
    clearUpload();
    clearVideoAlert();
    const videoResult = $('#videoResult');
    if (videoResult) videoResult.hidden = true;
    closeSettings();
    renderConversations();
    renderGallery();
    renderVideoGallery();
    renderVideoStory();
    renderClodBox();
    newChat(false);
    if (res) state.auth = authFromPayload(res);
    if (state.auth.authenticated) {
      // Acesso público continua valendo: recomeça como visitante anônimo (novo cookie de cliente).
      state.entered = false;
      await enterApp(true);
      return;
    }
    state.auth.authenticated = false;
    state.auth.account = null;
    renderAuthUI();
    showGate({ message: 'Você saiu deste dispositivo.' });
  }

  // ------------------------------------------------------------------ Status / modelos
  function startStatusPolling() {
    stopStatusPolling();
    state.statusTimer = window.setInterval(() => {
      if (!state.entered || document.hidden) return;
      loadStatus().catch(() => {});
    }, 25000);
  }

  function stopStatusPolling() {
    if (state.statusTimer) { window.clearInterval(state.statusTimer); state.statusTimer = null; }
  }

  let statusRequestInFlight = false;
  async function loadStatus() {
    if (statusRequestInFlight) return;
    statusRequestInFlight = true;
    try {
      const data = await api('/api/status', { timeout: 20000 });
      state.status = data;
      if (data.access) {
        state.auth = authFromPayload(data.access);
      }
      renderServiceUI();
      renderAuthUI();
      renderSettingsDynamic();
    } finally {
      statusRequestInFlight = false;
    }
  }

  function renderServiceUI() {
    const st = state.status;
    const chat = st && st.services ? st.services.chat : null;
    const image = st && st.services ? st.services.image : null;
    const pill = $('#servicePill');
    const pillText = $('#servicePillText');
    const pillShort = $('#servicePillShort');
    const sysDot = $('#sysDot');
    const sysTitle = $('#sysTitle');
    const sysSub = $('#sysSub');
    const primary = st && st.providers ? st.providers.find((p) => p.primary) : null;
    const primaryTask = primary ? primary.tasks.chat : null;

    if (pill && pillText) {
      pill.classList.remove('is-ok', 'is-warn', 'is-bad');
      let label;
      let shortLabel;
      if (!chat || !chat.configured) {
        pill.classList.add('is-bad'); label = 'IA não configurada'; shortLabel = 'Sem IA';
      } else if (chat.state === 'ok') {
        pill.classList.add('is-ok'); label = 'Sistemas online'; shortLabel = 'Online';
      } else if (chat.state === 'degraded') {
        pill.classList.add('is-warn'); label = 'Chat parcial'; shortLabel = 'Parcial';
      } else if (chat.state === 'cooldown') {
        pill.classList.add('is-bad'); label = 'Chat em espera'; shortLabel = 'Em espera';
      } else {
        pill.classList.add('is-warn'); label = 'Verificando…'; shortLabel = 'Verificando';
      }
      pillText.textContent = label;
      if (pillShort) pillShort.textContent = shortLabel;
      pill.title = 'Serviços de IA: ' + label;
    }
    if (sysDot && sysTitle && sysSub) {
      sysDot.classList.remove('is-ok', 'is-bad');
      if (!chat || !chat.configured) {
        sysDot.classList.add('is-bad');
        sysTitle.textContent = 'IA não configurada';
        sysSub.textContent = 'Adicione um provedor no .env';
      } else if (chat.state === 'cooldown') {
        sysDot.classList.add('is-bad');
        sysTitle.textContent = 'Serviço em espera';
        const rem = primaryTask && primaryTask.cooldown_remaining ? formatDuration(primaryTask.cooldown_remaining) : '';
        sysSub.textContent = rem ? ('Nova tentativa em ' + rem) : 'Provedores em intervalo';
      } else if (chat.state === 'ok') {
        sysDot.classList.add('is-ok');
        sysTitle.textContent = 'JARVIS online';
        sysSub.textContent = (primary ? primary.display_name + ' · ' + (primaryTask && primaryTask.model) : 'Provedor pronto');
      } else {
        sysTitle.textContent = 'Serviço instável';
        sysSub.textContent = primary ? (primary.display_name + ' com falhas recentes') : 'Verifique os provedores';
      }
    }

    const engineNote = $('#imageEngineNote');
    if (engineNote) {
      engineNote.textContent = imageServiceText(image);
    }
    renderImageEngines();
    renderVideoEngine();
    renderEmailNote();
  }

  function imageServiceText(image) {
    if (!state.status) return 'Verificando serviços de imagem…';
    if (!image || !image.configured) return 'Nenhum serviço de imagem configurado no servidor.';
    if (image.state === 'ok') return 'Serviço de imagem disponível.';
    if (image.state === 'degraded') return 'Serviço de imagem disponível por provedor alternativo (há um provedor em espera).';
    if (image.state === 'cooldown') return 'Serviço de imagem em intervalo de espera por cota ou falha recente.';
    return 'Serviço de imagem indisponível.';
  }

  function stateLabel(value) {
    const map = {
      ok: ['Disponível', 'tag-ok'], degraded: ['Com falhas', 'tag-warn'], cooldown: ['Em espera', 'tag-warn'],
      error: ['Com erro', 'tag-warn'], unknown: ['Ainda não usado', ''], disabled: ['Desativado', ''],
      not_configured: ['Não configurado', 'tag-bad'],
    };
    return map[value] || [value || '—', ''];
  }

  function renderImageEngines() {
    const box = $('#imageEngines');
    if (!box || !state.status) return;
    box.innerHTML = '';
    const head = make('span', 'eyebrow', 'Provedores de imagem');
    box.appendChild(head);
    const list = (state.status.providers || []).filter((p) => p.configured_image);
    if (!list.length) {
      box.appendChild(make('p', 'help', 'Nenhum provedor de imagem configurado. Defina GEMINI_IMAGE_MODEL (com cota) ou OPENAI_API_KEY + OPENAI_IMAGE_MODEL.'));
      return;
    }
    for (const p of list) {
      const task = p.tasks.image;
      const row = make('div', 'engine-row');
      const left = make('span', '', p.display_name + (task.model ? ' · ' + task.model : ''));
      const [text, cls] = stateLabel(task.state);
      const tag = make('span', 'tag ' + cls, text);
      row.appendChild(left);
      row.appendChild(tag);
      box.appendChild(row);
      if (task.last_error && task.last_error.message) {
        const note = make('p', 'provider-note', task.last_error.message);
        box.appendChild(note);
      }
    }
  }

  function renderEmailNote() {
    const note = $('#emailNote');
    if (!note || !state.status) return;
    const emailOn = !!state.status.email_configured;
    note.textContent = emailOn
      ? 'Envio de e-mail ativo: sua mensagem é encaminhada por SMTP para a caixa de entrada do suporte.'
      : 'O envio automático de e-mail não está ativo neste servidor: a mensagem fica registrada com protocolo, mas ninguém é notificado por e-mail.';
    const hint = $('#supportGithubHint');
    if (hint) hint.hidden = emailOn;
  }

  async function loadModels() {
    const data = await api('/api/models', { timeout: 25000 });
    state.models = {
      chat: Array.isArray(data.chat) ? data.chat : [],
      image: Array.isArray(data.image) ? data.image : [],
      primary: data.primary || null,
    };
    populateModelSelect();
  }

  function populateModelSelect() {
    const select = $('#modelSelect');
    if (!select) return;
    select.innerHTML = '';
    const autoOpt = document.createElement('option');
    autoOpt.value = '';
    autoOpt.textContent = 'Automático (prioridade do servidor)';
    select.appendChild(autoOpt);

    const groups = new Map();
    for (const item of state.models.chat) {
      const key = item.provider_name || item.group || item.provider;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(item);
    }
    for (const [groupName, items] of groups.entries()) {
      const og = document.createElement('optgroup');
      og.label = groupName;
      for (const item of items) {
        const opt = document.createElement('option');
        opt.value = item.provider + '::' + item.model;
        opt.textContent = item.model + (item.default ? '  · padrão' : '');
        og.appendChild(opt);
      }
      select.appendChild(og);
    }

    // Restaura a escolha salva, se ainda existir na lista
    let saved = null;
    try { saved = JSON.parse(store.get(STORE.model, 'null')); } catch (_) { saved = null; }
    const exists = saved && saved.provider && saved.model && state.models.chat.some((m) => m.provider === saved.provider && m.model === saved.model);
    if (exists) {
      state.selectedModel = { provider: saved.provider, model: saved.model };
      select.value = saved.provider + '::' + saved.model;
      select.dataset.lastValue = select.value;
    } else {
      state.selectedModel = null;
      select.value = '';
      select.dataset.lastValue = '';
      if (saved) store.remove(STORE.model);
    }
  }

  function onModelChange() {
    const select = $('#modelSelect');
    const value = select.value;
    if (!value) {
      state.selectedModel = null;
      store.remove(STORE.model);
      toast('Modelo automático: o JARVIS usa o provedor principal e tenta os demais se necessário.', 'ok');
      return;
    }
    const idx = value.indexOf('::');
    const provider = value.slice(0, idx);
    const model = value.slice(idx + 2);
    state.selectedModel = { provider, model };
    store.set(STORE.model, JSON.stringify({ provider, model }));
    select.dataset.lastValue = value;
    toast('Modelo selecionado: ' + providerLabel(provider) + ' · ' + model, 'ok');
  }

  // ------------------------------------------------------------------ Drawer de configurações
  function openSettings() {
    const drawer = $('#settingsDrawer');
    const scrim = $('#drawerScrim');
    if (!drawer || !scrim) return;
    drawer.classList.add('is-open');
    drawer.setAttribute('aria-hidden', 'false');
    scrim.hidden = false;
    closeSidebar();
    renderSettingsDynamic();
    loadStatus().catch(() => {});
    loadModels().then(populateModelSelect).catch(() => {});
    $('#closeSettingsBtn').focus();
  }

  function closeSettings() {
    const drawer = $('#settingsDrawer');
    const scrim = $('#drawerScrim');
    if (drawer) { drawer.classList.remove('is-open'); drawer.setAttribute('aria-hidden', 'true'); }
    if (scrim) scrim.hidden = true;
  }

  function renderAuthUI() {
    const account = state.auth.account;
    const logged = !!(account && account.email);
    const googleConfigured = !!state.auth.google_login;
    const chip = $('#accountBtn');
    if (chip) {
      const onGate = state.auth.required && !state.auth.authenticated;
      chip.hidden = onGate || !(logged || googleConfigured);
      chip.classList.toggle('is-account', logged);
      chip.title = logged ? ('Conta: ' + account.email) : 'Entrar com Google';
      const avatar = $('#accountAvatar');
      const nameEl = $('#accountName');
      if (avatar) avatar.textContent = logged ? accountInitials(account) : 'G';
      if (nameEl) nameEl.textContent = logged ? (account.name || account.email) : 'Entrar com Google';
    }
    const card = $('#accountCard');
    if (card) card.hidden = !logged;
    if (logged) {
      const cardAvatar = $('#accountCardAvatar');
      const cardName = $('#accountCardName');
      const cardEmail = $('#accountCardEmail');
      if (cardAvatar) cardAvatar.textContent = accountInitials(account);
      if (cardName) cardName.textContent = account.name || 'Conta Google';
      if (cardEmail) cardEmail.textContent = account.email;
    }
    const settingsGoogle = $('#settingsGoogleLogin');
    if (settingsGoogle) settingsGoogle.hidden = !(googleConfigured && !logged);
    const help = $('#accessHelp');
    if (help) {
      const keysHelp = 'As chaves dos provedores de IA ficam somente no servidor, em variáveis de ambiente (.env), e nunca são enviadas ao navegador. A chave opcional da sua conta CLōD fica salva somente neste navegador (separada por conta Google) e é usada apenas para gerar os seus vídeos.';
      if (logged) {
        help.textContent = 'Você entrou com sua conta do Google. Suas conversas, imagens e limites ficam vinculados a esta conta no servidor; ao sair, o histórico desta conta não fica visível neste navegador. ' + keysHelp;
      } else if (state.auth.google_login_required) {
        help.textContent = 'É necessário entrar com uma conta do Google para usar o JARVIS AI. ' + keysHelp;
      } else if (state.auth.open_access) {
        help.textContent = 'Acesso livre: qualquer pessoa pode usar o JARVIS AI sem código de acesso, dentro dos limites diários do servidor. Você pode entrar com o Google para manter sua conta e seu histórico. ' + keysHelp;
      } else {
        help.textContent = 'Acesso protegido por código ou conta do Google. ' + keysHelp;
      }
    }
    const logoutBtn = $('#logoutBtn');
    if (logoutBtn) {
      logoutBtn.hidden = !(logged || (state.auth.required && state.auth.authenticated));
      const label = logoutBtn.querySelector('span');
      if (label) label.textContent = logged ? 'Sair da conta Google neste dispositivo' : 'Sair deste dispositivo';
    }
  }

  function renderSettingsDynamic() {
    renderUsage();
    renderProviders();
    renderAuthUI();
    renderVoiceSupportNote();
  }

  function bar(value, max) {
    const wrap = make('div', 'bar');
    const fill = document.createElement('i');
    const pct = max > 0 ? Math.min(100, Math.max(0, (Number(value) / Number(max)) * 100)) : 0;
    fill.style.width = pct.toFixed(1) + '%';
    wrap.appendChild(fill);
    return wrap;
  }

  function renderUsage() {
    const box = $('#usageList');
    const note = $('#usageNote');
    if (!box) return;
    box.innerHTML = '';
    const st = state.status;
    if (!st || !st.usage) {
      box.appendChild(make('p', 'help', 'Carregando informações de uso…'));
      return;
    }
    const u = st.usage;
    const lim = st.limits || limits();
    const req = u.requests || { client: {}, global: {} };
    const cChat = (req.client && req.client.chat) || 0;
    const gChat = (req.global && req.global.chat) || 0;
    const cImg = (req.client && req.client.image) || 0;
    const gImg = (req.global && req.global.image) || 0;
    const cVid = (req.client && req.client.video) || 0;
    const gVid = (req.global && req.global.video) || 0;
    const cVidOwn = (req.client && req.client.video_own) || 0;

    const chatBlock = make('div', 'usage-block');
    chatBlock.appendChild(make('div', 'eyebrow', 'Mensagens de chat hoje'));
    const addRow = (parent, label, value, max) => {
      const row = make('div', 'usage-row');
      row.appendChild(make('span', '', label));
      row.appendChild(make('b', '', value));
      parent.appendChild(row);
      if (max !== undefined) parent.appendChild(bar(value, max));
    };
    addRow(chatBlock, 'Você (respostas recebidas)', formatNumber(cChat) + ' / ' + formatNumber(lim.daily_requests_per_user), lim.daily_requests_per_user);
    addRow(chatBlock, 'Servidor (global)', formatNumber(gChat) + ' / ' + formatNumber(lim.daily_requests_global), lim.daily_requests_global);
    addRow(chatBlock, 'Por minuto (você)', 'até ' + formatNumber(lim.rate_limit_per_minute) + ' mensagens');
    addRow(chatBlock, 'Respostas sem uso informado', 'descontadas do limite, fora da soma de tokens');
    box.appendChild(chatBlock);

    const imgBlock = make('div', 'usage-block');
    imgBlock.appendChild(make('div', 'eyebrow', 'Imagens geradas hoje'));
    addRow(imgBlock, 'Você', formatNumber(cImg) + ' / ' + formatNumber(lim.daily_image_requests_per_user), lim.daily_image_requests_per_user);
    addRow(imgBlock, 'Servidor (global)', formatNumber(gImg) + ' / ' + formatNumber(lim.daily_image_requests_global), lim.daily_image_requests_global);
    box.appendChild(imgBlock);

    const vidBlock = make('div', 'usage-block');
    vidBlock.appendChild(make('div', 'eyebrow', 'Vídeos gerados hoje'));
    addRow(vidBlock, 'Você (cota do servidor)', formatNumber(cVid) + ' / ' + formatNumber(lim.daily_video_requests_per_user), lim.daily_video_requests_per_user);
    addRow(vidBlock, 'Servidor (global)', formatNumber(gVid) + ' / ' + formatNumber(lim.daily_video_requests_global), lim.daily_video_requests_global);
    addRow(vidBlock, 'Você com sua conta CLōD (pelo JARVIS)', formatNumber(cVidOwn) + ' / ' + formatNumber(lim.daily_video_requests_per_user), lim.daily_video_requests_per_user);
    vidBlock.appendChild(make('p', 'help', state.clodKey
      ? 'Conta CLōD conectada neste navegador: são 3 vídeos grátis por dia por usuário CLōD, controlados pelo CLōD. Trocar de chave na mesma conta não renova a cota.'
      : 'A cota gratuita da conta CLōD (3 vídeos por dia por usuário CLōD) é usada quando você conecta a sua chave na seção Vídeos.'));
    box.appendChild(vidBlock);

    const tokenBlock = make('div', 'usage-block');
    tokenBlock.appendChild(make('div', 'eyebrow', 'Tokens medidos hoje (chat)'));
    const rows = u.by_provider_chat || [];
    if (!rows.length) {
      tokenBlock.appendChild(make('p', 'help', 'Nenhuma tentativa de chat registrada hoje.'));
    } else {
      for (const r of rows) {
        const line = make('div', 'usage-row');
        line.appendChild(make('span', '', providerLabel(r.provider)));
        line.appendChild(make('b', '', formatNumber(r.total_tokens) + ' tokens'));
        tokenBlock.appendChild(line);
        const detail = 'entrada ' + formatNumber(r.prompt_tokens) + ' · saída ' + formatNumber(r.output_tokens) +
          ' · medidos em ' + formatNumber(r.measured_attempts) + ' de ' + formatNumber(r.attempts) + ' tentativa(s)' +
          (r.failed_attempts ? ' · ' + formatNumber(r.failed_attempts) + ' falha(s)' : '');
        tokenBlock.appendChild(make('div', 'usage-tokens', detail));
        if (r.ok_without_usage) {
          const warn = make('div', 'usage-tokens', formatNumber(r.ok_without_usage) + ' resposta(s) sem uso informado pelo provedor (não somadas).');
          warn.style.color = '#ffd28a';
          tokenBlock.appendChild(warn);
        }
      }
    }
    const imgRows = (u.by_provider_image || []).filter((r) => Number(r.total_tokens) > 0);
    if (imgRows.length) {
      tokenBlock.appendChild(make('div', 'usage-tokens', 'Imagens: ' + imgRows.map((r) => providerLabel(r.provider) + ' ' + formatNumber(r.total_tokens) + ' tokens').join(' · ')));
    }
    box.appendChild(tokenBlock);

    if (note) {
      const since = u.since_utc ? ('Período: desde ' + formatDateTime(u.since_utc) + ' (meia-noite UTC). ') : '';
      note.textContent = since + (u.note || '');
    }
  }

  function renderProviders() {
    const box = $('#providersList');
    if (!box) return;
    box.innerHTML = '';
    const st = state.status;
    if (!st || !st.providers) {
      box.appendChild(make('p', 'help', 'Carregando provedores…'));
      return;
    }
    for (const p of st.providers) {
      const card = make('div', 'provider');
      const head = make('div', 'provider-head');
      head.appendChild(make('strong', '', p.display_name));
      const configured = p.configured_chat || p.configured_image;
      head.appendChild(make('span', 'tag ' + (configured ? 'tag-ok' : ''), configured ? 'configurado' : 'não configurado'));
      card.appendChild(head);
      const tasks = make('div', 'provider-tasks');
      for (const [key, label] of [['chat', 'Chat'], ['image', 'Imagem']]) {
        const t = p.tasks ? p.tasks[key] : null;
        if (!t) continue;
        if (t.state === 'disabled') {
          if (!configured) continue;
          const line = make('div', 'task-line');
          line.appendChild(make('span', 'task-name', label));
          line.appendChild(make('span', 'mono', 'desativado'));
          tasks.appendChild(line);
          continue;
        }
        const line = make('div', 'task-line');
        const name = make('span', 'task-name');
        const dot = make('span', 'state-dot is-' + t.state);
        name.appendChild(dot);
        name.appendChild(document.createTextNode(label + ' · ' + (t.model || '—')));
        line.appendChild(name);
        const [txt] = stateLabel(t.state);
        let detail = txt;
        if (t.state === 'cooldown' && t.cooldown_remaining) detail = 'em espera ' + formatDuration(t.cooldown_remaining);
        line.appendChild(make('span', 'mono', detail));
        tasks.appendChild(line);
        if (t.last_error && t.last_error.code) {
          const errLine = make('div', 'provider-note', 'Último erro: ' + t.last_error.code + (t.last_error.message ? ' — ' + t.last_error.message : ''));
          tasks.appendChild(errLine);
        }
      }
      card.appendChild(tasks);
      box.appendChild(card);
    }
  }

  // ================================================================== CHAT
  function setWelcomeVisible(visible) {
    const welcome = $('#welcome');
    if (welcome) welcome.hidden = !visible;
  }

  function clearNode(node) { while (node && node.firstChild) node.removeChild(node.firstChild); }

  function scrollChat(force = false) {
    const box = $('#chatScroll');
    if (!box) return;
    const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 160;
    if (force || nearBottom) box.scrollTop = box.scrollHeight;
  }

  function renderMessages() {
    const box = $('#messages');
    if (!box) return;
    clearNode(box);
    for (const msg of state.messages) box.appendChild(messageElement(msg));
    setWelcomeVisible(state.messages.length === 0);
    scrollChat(true);
  }

  function appendMessageNode(msg) {
    const box = $('#messages');
    if (!box) return null;
    const node = messageElement(msg);
    box.appendChild(node);
    setWelcomeVisible(state.messages.length === 0);
    scrollChat(true);
    return node;
  }

  function makeAction(iconName, label, action, msgId) {
    const btn = make('button', 'msg-action');
    btn.type = 'button';
    btn.dataset.action = action;
    if (msgId) btn.dataset.msgId = String(msgId);
    btn.appendChild(icon(iconName));
    btn.appendChild(make('span', '', label));
    return btn;
  }

  function messageElement(msg) {
    const isUser = msg.role === 'user';
    const wrap = make('div', 'msg ' + (isUser ? 'msg-user' : 'msg-assistant'));
    if (msg.id) wrap.dataset.id = String(msg.id);
    if (!isUser) {
      const avatar = make('span', 'avatar', 'J');
      avatar.setAttribute('aria-hidden', 'true');
      wrap.appendChild(avatar);
    }
    const body = make('div', 'msg-body');
    const bubble = make('div', 'bubble');
    if (isUser) {
      if (msg.image && msg.image.url) {
        const figure = make('figure', 'bubble-image');
        const link = document.createElement('a');
        link.href = msg.image.url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.title = 'Abrir imagem em tamanho real';
        const img = document.createElement('img');
        img.src = msg.image.url;
        img.alt = 'Imagem enviada para análise';
        img.loading = 'lazy';
        img.decoding = 'async';
        img.addEventListener('error', () => figure.remove());
        link.appendChild(img);
        figure.appendChild(link);
        body.appendChild(figure);
      }
      if (msg.content) {
        bubble.classList.add('bubble-user');
        bubble.textContent = msg.content;
        body.appendChild(bubble);
      }
      if (msg.created_at_iso) wrap.title = formatDateTime(msg.created_at_iso);
    } else {
      bubble.classList.add('md');
      bubble.innerHTML = renderMarkdown(msg.content || '');
      const meta = make('div', 'msg-meta');
      if (msg.provider) meta.appendChild(make('span', 'tag', providerLabel(msg.provider) + (msg.model ? ' · ' + msg.model : '')));
      if (msg.latency_ms != null) meta.appendChild(make('span', '', formatMs(msg.latency_ms)));
      const usage = msg.usage;
      if (usage && usage.measured) {
        let tokenText = formatNumber(usage.total_tokens) + ' tokens (medido)';
        const detail = [];
        if (usage.prompt_tokens != null) detail.push('entrada ' + formatNumber(usage.prompt_tokens));
        if (usage.output_tokens != null) detail.push('saída ' + formatNumber(usage.output_tokens));
        if (usage.thoughts_tokens) detail.push('raciocínio ' + formatNumber(usage.thoughts_tokens));
        const tag = make('span', 'tag tag-measured', tokenText);
        tag.title = 'Uso informado pelo provedor: ' + detail.join(' · ');
        meta.appendChild(tag);
      } else {
        const tag = make('span', 'tag tag-warn', 'uso não informado pelo provedor');
        tag.title = 'O provedor não retornou metadados de uso nesta resposta; os tokens não entram nas somas.';
        meta.appendChild(tag);
      }
      if (msg.fallback_used) meta.appendChild(make('span', 'tag tag-warn', 'fallback'));
      body.appendChild(bubble);
      if (meta.childNodes.length) body.appendChild(meta);

      const actions = make('div', 'msg-actions');
      const copyBtn = makeAction('copy', 'Copiar', 'copy', msg.id);
      const speakBtn = makeAction('volume', 'Ouvir', 'speak', msg.id);
      if (!state.voice.supported) speakBtn.hidden = true;
      actions.appendChild(copyBtn);
      actions.appendChild(speakBtn);
      body.appendChild(actions);
    }
    wrap.appendChild(body);
    return wrap;
  }

  function showTyping(baseText = 'JARVIS está pensando…') {
    const typing = $('#typing');
    const text = $('#typingText');
    if (!typing) return;
    typing.hidden = false;
    state.typingBase = baseText;
    if (text) text.textContent = baseText;
    scrollChat(true);
    if (state.typingTimer) window.clearInterval(state.typingTimer);
    if (state.typingSlowTimer) window.clearTimeout(state.typingSlowTimer);
    const started = Date.now();
    state.typingTimer = window.setInterval(() => {
      if (text) text.textContent = state.typingBase + ' ' + Math.round((Date.now() - started) / 1000) + 's';
    }, 1000);
    state.typingSlowTimer = window.setTimeout(() => {
      if (text && !typing.hidden) text.textContent = 'Ainda processando. Modelos mais lentos ou fallback podem levar até 1 minuto.';
    }, 12000);
    scrollChat(true);
  }

  function hideTyping() {
    const typing = $('#typing');
    if (typing) typing.hidden = true;
    if (state.typingTimer) { window.clearInterval(state.typingTimer); state.typingTimer = null; }
    if (state.typingSlowTimer) { window.clearTimeout(state.typingSlowTimer); state.typingSlowTimer = null; }
  }

  function clearChatAlerts() {
    const box = $('#chatAlerts');
    if (box) clearNode(box);
  }

  function showChatAlert(message, { type = 'err', retry = false, title = '' } = {}) {
    const box = $('#chatAlerts');
    if (!box) return;
    clearNode(box);
    const alert = make('div', 'chat-alert' + (type === 'ok' ? ' is-ok' : ''));
    alert.setAttribute('role', type === 'err' ? 'alert' : 'status');
    alert.appendChild(icon(type === 'ok' ? 'check' : 'alert'));
    const content = make('div');
    if (title) content.appendChild(make('strong', '', title));
    content.appendChild(make('span', '', message));
    alert.appendChild(content);
    if (retry && state.failedText) {
      const retryBtn = make('button', 'btn btn-glass btn-sm', 'Tentar novamente');
      retryBtn.type = 'button';
      retryBtn.dataset.action = 'retry-chat';
      alert.appendChild(retryBtn);
    }
    const close = make('button', 'chat-alert-close');
    close.type = 'button';
    close.setAttribute('aria-label', 'Fechar aviso');
    close.appendChild(icon('x'));
    close.dataset.action = 'close-alert';
    alert.appendChild(close);
    box.appendChild(alert);
  }

  function showChatError(message) {
    showChatAlert(message, { type: 'err', retry: true, title: 'Não foi possível responder' });
  }

  function updateCharCount() {
    const input = $('#chatInput');
    const counter = $('#charCount');
    if (!input || !counter) return;
    const max = limits().max_input_chars;
    const len = input.value.length;
    counter.textContent = formatNumber(len) + ' / ' + formatNumber(max);
    counter.classList.toggle('is-over', len > max);
    counter.classList.toggle('is-near', len <= max && len >= max * 0.9);
  }

  function autoGrow() {
    const input = $('#chatInput');
    if (!input) return;
    input.style.height = 'auto';
    input.style.height = Math.min(190, Math.max(26, input.scrollHeight)) + 'px';
  }

  function setSendingUI(sending) {
    const btn = $('#sendBtn');
    const label = $('#sendLabel');
    if (btn) {
      btn.classList.toggle('is-loading', sending);
      btn.disabled = sending;
      btn.setAttribute('aria-busy', sending ? 'true' : 'false');
    }
    if (label) label.textContent = sending ? 'Enviando…' : 'Enviar';
    const attachBtn = $('#attachBtn');
    if (attachBtn) attachBtn.disabled = sending || state.uploading;
    const attachRemove = $('#attachRemove');
    if (attachRemove) attachRemove.disabled = !!state.uploading;
  }

  // ------------------------------------------------------------------ Anexo de imagem (visão)
  function maxUploadBytes() {
    return Number(limits().max_upload_bytes) || (5 * 1024 * 1024);
  }

  function revokeUploadPreview() {
    if (state.uploadPreviewUrl) {
      try { URL.revokeObjectURL(state.uploadPreviewUrl); } catch (_) { /* ignorar */ }
      state.uploadPreviewUrl = null;
    }
  }

  function renderAttachPreview() {
    const box = $('#attachPreview');
    const thumb = $('#attachThumb');
    const nameEl = $('#attachName');
    const metaEl = $('#attachMeta');
    const loading = $('#attachLoading');
    const attachBtn = $('#attachBtn');
    if (attachBtn) attachBtn.disabled = !!(state.uploading || state.sending);
    const removeBtn = $('#attachRemove');
    if (removeBtn) removeBtn.disabled = !!state.uploading;
    if (!box) return;
    if (!state.uploading && !state.upload) {
      box.hidden = true;
      if (thumb) thumb.removeAttribute('src');
      return;
    }
    box.hidden = false;
    box.classList.toggle('is-uploading', !!state.uploading);
    if (thumb) {
      const src = state.uploadPreviewUrl || (state.upload && state.upload.url) || '';
      if (src) thumb.src = src; else thumb.removeAttribute('src');
    }
    if (loading) loading.hidden = !state.uploading;
    const fileName = (state.upload && state.upload.file_name) || state.pendingUploadName || 'Imagem';
    const size = (state.upload && state.upload.size_bytes) || state.pendingUploadSize || 0;
    if (nameEl) nameEl.textContent = fileName;
    if (metaEl) {
      if (state.uploading) {
        metaEl.textContent = 'Enviando imagem' + (size ? ' · ' + formatBytes(size) : '') + '…';
      } else {
        metaEl.textContent = (size ? formatBytes(size) + ' · ' : '') + 'Pronta para enviar';
      }
    }
  }

  function clearUpload() {
    revokeUploadPreview();
    state.upload = null;
    state.uploading = false;
    state.pendingUploadName = '';
    state.pendingUploadSize = 0;
    const input = $('#imageFile');
    if (input) input.value = '';
    renderAttachPreview();
  }

  function readFileAsDataUrl(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ''));
      reader.onerror = () => reject(new Error('Não foi possível ler o arquivo selecionado.'));
      reader.readAsDataURL(file);
    });
  }

  async function handleImageFile(file) {
    if (!file) return;
    if (state.sending) {
      toast('Aguarde a resposta atual terminar para anexar outra imagem.', 'err');
      return;
    }
    if (state.uploading) {
      toast('Aguarde o envio da imagem atual terminar.', 'err');
      return;
    }
    const type = String(file.type || '').toLowerCase();
    if (!ACCEPTED_IMAGE_TYPES.includes(type)) {
      showChatAlert('Formato não suportado. Anexe uma imagem PNG, JPG ou WEBP.');
      return;
    }
    if (file.size > maxUploadBytes()) {
      showChatAlert('A imagem tem ' + formatBytes(file.size) + ' e excede o limite de ' + formatBytes(maxUploadBytes()) + '. Escolha uma imagem menor.');
      return;
    }
    clearChatAlerts();
    clearUpload();
    state.uploading = true;
    state.pendingUploadName = file.name || 'imagem';
    state.pendingUploadSize = file.size;
    try { state.uploadPreviewUrl = URL.createObjectURL(file); } catch (_) { state.uploadPreviewUrl = null; }
    renderAttachPreview();
    try {
      const dataUrl = await readFileAsDataUrl(file);
      const res = await api('/api/uploads', {
        method: 'POST', body: { image_base64: dataUrl, file_name: file.name || 'imagem' }, timeout: 60000,
      });
      const upload = res && res.upload;
      if (!upload || !upload.id) throw new Error('O servidor não confirmou o envio da imagem.');
      state.upload = upload;
      state.pendingUploadName = '';
      state.pendingUploadSize = 0;
      state.uploading = false;
      renderAttachPreview();
      const input = $('#chatInput');
      if (input) input.focus();
    } catch (err) {
      clearUpload();
      if (err && err.status === 401) return;
      showChatAlert(friendlyError(err));
    }
  }

  function newChat(focus = true) {
    state.requestSeq = (state.requestSeq || 0) + 1;
    stopSpeaking();
    clearChatAlerts();
    state.conversationId = null;
    state.messages = [];
    state.failedText = null;
    if (!state.sending) clearUpload();
    store.remove(STORE.conv);
    if (!state.sending) hideTyping();
    renderMessages();
    renderConversations();
    if (state.view !== 'chat') switchView('chat', false);
    closeSidebar();
    if (focus) { const input = $('#chatInput'); if (input) input.focus(); }
  }

  async function restoreConversation() {
    const saved = store.get(STORE.conv, '');
    if (!saved || !/^[a-f0-9]{32}$/.test(saved)) return;
    try {
      const data = await api('/api/conversations/' + encodeURIComponent(saved), { timeout: 20000 });
      state.conversationId = data.conversation.id;
      state.messages = data.messages || [];
      renderMessages();
      renderConversations();
    } catch (err) {
      if (err && err.status === 404) { store.remove(STORE.conv); state.conversationId = null; }
      else if (!(err && err.status === 401)) throw err;
    }
  }

  async function loadConversations() {
    const data = await api('/api/conversations', { timeout: 20000 });
    state.conversations = data.conversations || [];
    renderConversations();
  }

  function renderConversations() {
    const box = $('#historyList');
    const count = $('#historyCount');
    if (count) count.textContent = String(state.conversations.length);
    if (!box) return;
    clearNode(box);
    if (!state.conversations.length) {
      box.appendChild(make('p', 'history-empty', 'Nenhuma conversa ainda. Envie uma mensagem para começar.'));
      return;
    }
    for (const conv of state.conversations) {
      const item = make('div', 'history-item' + (conv.id === state.conversationId ? ' is-active' : ''));
      item.dataset.id = conv.id;
      const open = make('button', 'history-open');
      open.type = 'button';
      open.dataset.action = 'open-conversation';
      open.dataset.id = conv.id;
      open.title = conv.title || 'Conversa';
      open.appendChild(make('span', 'history-title', conv.title || 'Nova conversa'));
      const date = new Date(Number(conv.updated_at || conv.created_at || 0) * 1000);
      open.appendChild(make('span', 'history-date', formatWhen(conv.updated_at || conv.created_at) + (date.getTime() ? '' : '')));
      item.appendChild(open);
      const del = make('button', 'history-del');
      del.type = 'button';
      del.dataset.action = 'delete-conversation';
      del.dataset.id = conv.id;
      del.setAttribute('aria-label', 'Excluir conversa ' + (conv.title || ''));
      del.title = 'Excluir conversa';
      del.appendChild(icon('trash'));
      item.appendChild(del);
      box.appendChild(item);
    }
  }

  async function openConversation(id) {
    if (!id) return;
    if (state.sending) { toast('Aguarde a resposta atual terminar antes de abrir outra conversa.', 'err'); return; }
    closeSidebar();
    try {
      const data = await api('/api/conversations/' + encodeURIComponent(id), { timeout: 20000 });
      state.requestSeq = (state.requestSeq || 0) + 1;
      stopSpeaking();
      clearChatAlerts();
      state.failedText = null;
      clearUpload();
      state.conversationId = data.conversation.id;
      state.messages = data.messages || [];
      store.set(STORE.conv, state.conversationId);
      renderMessages();
      renderConversations();
      if (state.view !== 'chat') switchView('chat', false);
    } catch (err) {
      if (err && err.status === 404) {
        toast('Essa conversa não existe mais.', 'err');
        store.remove(STORE.conv);
        loadConversations().catch(() => {});
        if (state.conversationId === id) newChat(false);
      } else if (!(err && err.status === 401)) {
        toast(friendlyError(err), 'err');
      }
    }
  }

  async function deleteConversation(id) {
    if (!id) return;
    let title = 'esta conversa';
    const found = state.conversations.find((c) => c.id === id);
    if (found && found.title) title = '"' + found.title + '"';
    if (!window.confirm('Excluir ' + title + '? Essa ação não pode ser desfeita.')) return;
    try {
      await api('/api/conversations/' + encodeURIComponent(id), { method: 'DELETE', timeout: 15000 });
      state.conversations = state.conversations.filter((c) => c.id !== id);
      if (state.conversationId === id) {
        if (!state.sending) { newChat(false); }
        else { state.conversationId = null; store.remove(STORE.conv); }
      }
      renderConversations();
      toast('Conversa excluída.', 'ok');
    } catch (err) {
      if (!(err && err.status === 401)) toast(friendlyError(err), 'err');
    }
  }

  async function sendMessage(rawText, opts = {}) {
    const typed = (rawText || '').trim();
    const upload = opts.useUpload === false ? null : state.upload;
    const text = typed || (upload ? DEFAULT_VISION_PROMPT : '');
    if (!text || state.sending) return;
    if (state.uploading) {
      showChatAlert('Aguarde o envio da imagem terminar antes de enviar a mensagem.');
      return;
    }
    const lim = limits();
    if (text.length > lim.max_input_chars) {
      showChatAlert('A mensagem excede o limite de ' + formatNumber(lim.max_input_chars) + ' caracteres. Reduza o texto e tente novamente.');
      return;
    }
    clearChatAlerts();
    stopSpeaking();
    if (state.view !== 'chat') switchView('chat', false);
    const appendUser = opts.appendUser !== false;
    const seq = state.requestSeq || 0;
    state.sending = true;
    state.failedText = text;
    setSendingUI(true);

    if (appendUser) {
      const userMsg = {
        id: 'temp-' + Date.now(), role: 'user', content: text,
        image: upload ? { id: upload.id, url: upload.url, file_name: upload.file_name } : null,
      };
      state.messages.push(userMsg);
      appendMessageNode(userMsg);
      const input = $('#chatInput');
      if (input) { input.value = ''; autoGrow(); updateCharCount(); }
    }
    showTyping(upload ? 'JARVIS está analisando a imagem…' : 'JARVIS está pensando…');

    try {
      const payload = { message: text, conversation_id: state.conversationId || null };
      if (upload) payload.image_id = upload.id;
      if (state.selectedModel) {
        payload.provider = state.selectedModel.provider;
        payload.model = state.selectedModel.model;
      }
      const res = await api('/api/chat', { method: 'POST', body: payload, timeout: 180000 });
      hideTyping();
      if (seq !== (state.requestSeq || 0)) { loadConversations().catch(() => {}); return; }
      // reconcilia o id (e a imagem) da mensagem do usuário
      const lastUser = [...state.messages].reverse().find((m) => m.role === 'user');
      if (lastUser && res.user_message) {
        if (res.user_message.id) lastUser.id = res.user_message.id;
        if (res.user_message.image) lastUser.image = res.user_message.image;
      }
      if (upload && state.upload && state.upload.id === upload.id) clearUpload();
      if (res.conversation) {
        state.conversationId = res.conversation.id;
        store.set(STORE.conv, state.conversationId);
      }
      const assistant = res.assistant_message;
      if (assistant) {
        state.messages.push(assistant);
        appendMessageNode(assistant);
        if (state.voice.autoRead && state.voice.supported) speakMessage(assistant.id, assistant.content);
      }
      state.failedText = null;
      loadConversations().catch(() => {});
      loadStatus().catch(() => {});
    } catch (err) {
      hideTyping();
      if (seq !== (state.requestSeq || 0)) { loadConversations().catch(() => {}); loadStatus().catch(() => {}); return; }
      if (err && err.status === 401) return;
      if (err && (err.code === 'model_unavailable' || err.code === 'invalid_model_selection')) {
        state.selectedModel = null;
        store.remove(STORE.model);
        populateModelSelect();
      }
      if (err && err.code === 'conversation_not_found') {
        state.conversationId = null;
        store.remove(STORE.conv);
      }
      if (err && err.code === 'upload_not_found') {
        // a imagem anexada expirou ou não existe mais: remova o anexo antes de tentar de novo
        if (upload && state.upload && state.upload.id === upload.id) clearUpload();
      }
      showChatError(friendlyError(err));
      loadConversations().catch(() => {});
      loadStatus().catch(() => {});
    } finally {
      state.sending = false;
      setSendingUI(false);
      if (state.view === 'chat') {
        const input = $('#chatInput');
        if (input && document.activeElement !== input) input.focus();
      }
    }
  }

  function onChatSubmit(evt) {
    evt.preventDefault();
    const input = $('#chatInput');
    if (!input) return;
    const text = input.value;
    if (state.uploading) {
      showChatAlert('Aguarde o envio da imagem terminar antes de enviar a mensagem.');
      return;
    }
    if (!text.trim() && !state.upload) {
      showChatAlert('Digite uma mensagem ou anexe uma imagem para o JARVIS analisar.');
      input.focus();
      return;
    }
    if (state.sending) return;
    if (state.stt.active) stopListening(false);
    sendMessage(text, { appendUser: true });
  }

  // ================================================================== VOZ (Web Speech API)
  function splitSpeechChunks(text) {
    const plain = plainFromMarkdown(text);
    if (!plain) return [];
    const sentences = plain.match(/[^.!?;:]+[.!?;:]*\s*/g) || [plain];
    const chunks = [];
    let current = '';
    for (const sentence of sentences) {
      const s = sentence.trim();
      if (!s) continue;
      if ((current + ' ' + s).trim().length <= 220) {
        current = (current ? current + ' ' : '') + s;
      } else {
        if (current) { chunks.push(current); current = ''; }
        if (s.length <= 220) { current = s; }
        else {
          const words = s.split(/\s+/);
          let part = '';
          for (const w of words) {
            if ((part + ' ' + w).trim().length > 220) { if (part) chunks.push(part); part = w; }
            else part = (part ? part + ' ' : '') + w;
          }
          if (part) current = part;
        }
      }
    }
    if (current) chunks.push(current);
    return chunks;
  }

  function pickVoice() {
    const voices = state.voice.voices;
    if (!voices.length) return null;
    if (state.voice.voiceURI) {
      const found = voices.find((v) => v.voiceURI === state.voice.voiceURI);
      if (found) return found;
    }
    return voices.find((v) => /^pt[-_]BR/i.test(v.lang)) || voices.find((v) => /^pt/i.test(v.lang)) || null;
  }

  function setUse(svg, name) {
    const use = svg && svg.querySelector('use');
    if (use) use.setAttribute('href', '#i-' + name);
  }

  function refreshVoiceButtons() {
    const speaking = state.voice.speaking;
    const stopSpeak = $('#stopSpeakBtn');
    const stopVoice = $('#stopVoiceBtn');
    if (stopSpeak) stopSpeak.hidden = !speaking;
    if (stopVoice) stopVoice.hidden = !speaking;
    $$('.msg-action[data-action="speak"]').forEach((btn) => {
      const active = speaking && btn.dataset.msgId === String(state.voice.speakingMsgId);
      btn.classList.toggle('is-speaking', active);
      const label = btn.querySelector('span');
      if (label) label.textContent = active ? 'Parar' : 'Ouvir';
      setUse(btn.querySelector('svg'), active ? 'stop' : 'volume');
    });
  }

  function finishSpeaking() {
    state.voice.speaking = false;
    state.voice.speakingMsgId = null;
    state.voice.chunks = [];
    state.voice.chunkIndex = 0;
    refreshVoiceButtons();
  }

  function speakNextChunk() {
    const v = state.voice;
    if (!v.speaking || v.cancelSpeak) return;
    if (v.chunkIndex >= v.chunks.length) { finishSpeaking(); return; }
    const utterance = new window.SpeechSynthesisUtterance(v.chunks[v.chunkIndex]);
    const voice = pickVoice();
    if (voice) { utterance.voice = voice; utterance.lang = voice.lang; } else { utterance.lang = 'pt-BR'; }
    utterance.rate = v.rate;
    utterance.pitch = 1;
    utterance.volume = 1;
    utterance.onend = () => {
      if (state.voice.cancelSpeak) return;
      state.voice.chunkIndex += 1;
      speakNextChunk();
    };
    utterance.onerror = (event) => {
      if (state.voice.cancelSpeak) return;
      const code = event && event.error;
      if (code === 'canceled' || code === 'interrupted') return;
      finishSpeaking();
      if (code === 'not-allowed') toast('O navegador bloqueou a leitura em voz alta. Toque novamente em Ouvir.', 'err');
    };
    try { v.synth.speak(utterance); } catch (_) { finishSpeaking(); }
  }

  function speakText(text, msgId) {
    if (!state.voice.supported) { toast('Leitura em voz alta não é suportada neste navegador.', 'err'); return; }
    const chunks = splitSpeechChunks(text);
    if (!chunks.length) return;
    stopSpeaking();
    const v = state.voice;
    v.cancelSpeak = false;
    v.chunks = chunks;
    v.chunkIndex = 0;
    v.speaking = true;
    v.speakingMsgId = msgId == null ? null : String(msgId);
    refreshVoiceButtons();
    // Pequeno atraso após cancel(): alguns navegadores ignoram speak() imediato.
    window.setTimeout(() => {
      if (state.voice.speaking && !state.voice.cancelSpeak && state.voice.chunkIndex === 0) speakNextChunk();
    }, 70);
  }

  function stopSpeaking() {
    const v = state.voice;
    v.cancelSpeak = true;
    if (v.synth) { try { v.synth.cancel(); } catch (_) { /* ignorar */ } }
    finishSpeaking();
  }

  function speakMessage(msgId, content) {
    if (!state.voice.supported) { toast('Leitura em voz alta não é suportada neste navegador.', 'err'); return; }
    if (state.voice.speaking && state.voice.speakingMsgId === String(msgId)) { stopSpeaking(); return; }
    speakText(content, msgId);
  }

  function testVoice() {
    if (!state.voice.supported) { toast('Leitura em voz alta não é suportada neste navegador.', 'err'); return; }
    stopSpeaking();
    speakText('Olá! Eu sou o JARVIS AI, criado por Daniel. Esta é uma amostra da minha voz.', 'test');
  }

  function populateVoiceSelect() {
    const select = $('#voiceSelect');
    if (!select) return;
    clearNode(select);
    const auto = document.createElement('option');
    auto.value = '';
    auto.textContent = 'Padrão do navegador (pt-BR)';
    select.appendChild(auto);
    const voices = state.voice.voices;
    for (const v of voices) {
      const opt = document.createElement('option');
      opt.value = v.voiceURI;
      opt.textContent = v.name + ' (' + v.lang + ')' + (v.default ? ' · padrão' : '');
      select.appendChild(opt);
    }
    const exists = voices.some((v) => v.voiceURI === state.voice.voiceURI);
    if (!exists) state.voice.voiceURI = '';
    select.value = state.voice.voiceURI;
    const rate = $('#voiceRate');
    const rateVal = $('#voiceRateValue');
    if (rate) rate.value = String(state.voice.rate);
    if (rateVal) rateVal.textContent = state.voice.rate.toFixed(1).replace('.', ',') + 'x';
    const autoRead = $('#autoReadToggle');
    if (autoRead) autoRead.checked = state.voice.autoRead;
  }

  function loadVoices() {
    if (!state.voice.supported || !state.voice.synth) return;
    let voices = [];
    try { voices = state.voice.synth.getVoices() || []; } catch (_) { voices = []; }
    voices = voices.filter((v) => v && v.voiceURI && v.name).slice().sort((a, b) => {
      const score = (v) => (/^pt[-_]BR/i.test(v.lang) ? 0 : /^pt/i.test(v.lang) ? 1 : 2);
      return score(a) - score(b) || String(a.name).localeCompare(String(b.name));
    });
    state.voice.voices = voices;
    populateVoiceSelect();
  }

  function renderVoiceSupportNote() {
    const note = $('#voiceSupportNote');
    if (!note) return;
    const parts = [];
    if (state.voice.supported) {
      parts.push(state.voice.voices.length
        ? 'Leitura por voz disponível com as vozes do seu navegador (' + state.voice.voices.length + ' encontradas).'
        : 'Leitura por voz suportada pelo navegador; as vozes do sistema ainda estão carregando.');
    } else {
      parts.push('Leitura em voz alta não é suportada neste navegador.');
    }
    if (state.stt.supported) {
      parts.push('Reconhecimento de fala pelo microfone disponível (o áudio é processado pelo navegador; digite se preferir).');
    } else {
      parts.push('Reconhecimento de fala pelo microfone não está disponível neste navegador — use Chrome ou Edge, ou digite sua mensagem.');
    }
    note.textContent = parts.join(' ');
  }

  function initVoice() {
    state.voice.supported = ('speechSynthesis' in window) && (typeof window.SpeechSynthesisUtterance !== 'undefined');
    state.voice.synth = state.voice.supported ? window.speechSynthesis : null;
    state.voice.voiceURI = store.get(STORE.voice, '') || '';
    let rate = parseFloat(store.get(STORE.rate, '1'));
    if (!Number.isFinite(rate)) rate = 1;
    state.voice.rate = Math.min(1.6, Math.max(0.6, rate));
    state.voice.autoRead = store.get(STORE.autoRead, '0') === '1';

    if (state.voice.supported) {
      loadVoices();
      try {
        if (typeof state.voice.synth.addEventListener === 'function') {
          state.voice.synth.addEventListener('voiceschanged', loadVoices);
        } else {
          state.voice.synth.onvoiceschanged = loadVoices;
        }
      } catch (_) { /* alguns navegadores não disparam o evento */ }
      window.setTimeout(loadVoices, 400);
      window.setTimeout(loadVoices, 1400);
    }

    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (Recognition) {
      try {
        const rec = new Recognition();
        rec.lang = 'pt-BR';
        rec.continuous = false;
        rec.interimResults = true;
        rec.maxAlternatives = 1;
        state.stt.recognition = rec;
        state.stt.supported = true;
        bindRecognition(rec);
      } catch (_) {
        state.stt.supported = false;
      }
    }

    const micBtn = $('#micBtn');
    if (micBtn) {
      micBtn.disabled = !state.stt.supported;
      micBtn.title = state.stt.supported ? 'Falar por voz' : 'Reconhecimento de voz não suportado neste navegador';
      micBtn.setAttribute('aria-label', state.stt.supported ? 'Falar por voz' : 'Reconhecimento de voz indisponível');
    }
    populateVoiceSelect();
    renderVoiceSupportNote();
    refreshVoiceButtons();
  }

  function setListeningUI(active) {
    state.stt.active = active;
    const micBtn = $('#micBtn');
    const input = $('#chatInput');
    if (micBtn) {
      micBtn.classList.toggle('is-recording', active);
      micBtn.setAttribute('aria-pressed', active ? 'true' : 'false');
      micBtn.setAttribute('aria-label', active ? 'Parar de ouvir' : 'Falar por voz');
      micBtn.title = active ? 'Parar de ouvir' : 'Falar por voz';
    }
    if (input) {
      input.placeholder = active ? 'Ouvindo… fale agora' : 'Pergunte algo ao JARVIS…';
    }
  }

  function applySpeechInput() {
    const input = $('#chatInput');
    if (!input) return;
    const text = (state.stt.baseText + state.stt.finalText + state.stt.interimText);
    const max = limits().max_input_chars;
    input.value = text.length > max ? text.slice(0, max) : text;
    autoGrow();
    updateCharCount();
  }

  function bindRecognition(rec) {
    rec.onstart = () => {
      setListeningUI(true);
    };
    rec.onresult = (event) => {
      let finalAdd = '';
      let interim = '';
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i];
        const transcript = result[0] ? result[0].transcript : '';
        if (result.isFinal) finalAdd += transcript; else interim += transcript;
      }
      if (finalAdd) state.stt.finalText += finalAdd;
      state.stt.interimText = interim;
      applySpeechInput();
    };
    rec.onerror = (event) => {
      const code = event && event.error ? event.error : 'unknown';
      if (code === 'aborted') return;
      state.stt.lastError = code;
      const messages = {
        'not-allowed': 'Permissão de microfone negada. Autorize o microfone nas configurações do navegador ou digite sua mensagem.',
        'service-not-allowed': 'O reconhecimento de voz não foi permitido neste contexto. Use HTTPS ou localhost e permita o microfone.',
        'no-speech': 'Nenhuma fala foi detectada. Tente novamente e fale mais perto do microfone.',
        'audio-capture': 'Nenhum microfone foi encontrado. Conecte um microfone ou digite sua mensagem.',
        'network': 'O reconhecimento de voz do navegador não conseguiu se conectar ao serviço de fala. Verifique sua internet ou digite sua mensagem.',
        'language-not-supported': 'O idioma português não é suportado pelo reconhecimento de voz deste navegador. Digite sua mensagem.',
      };
      toast(messages[code] || 'Não foi possível reconhecer a fala. Tente novamente ou digite sua mensagem.', 'err', 5200);
    };
    rec.onend = () => {
      const hadText = (state.stt.baseText + state.stt.finalText).trim().length > 0;
      setListeningUI(false);
      state.stt.interimText = '';
      state.stt.finalText = '';
      state.stt.baseText = '';
      state.stt.lastError = null;
      if (hadText) {
        applySpeechInput();
        const input = $('#chatInput');
        if (input) { autoGrow(); updateCharCount(); input.focus(); }
      }
    };
  }

  function toggleListening() {
    if (!state.stt.supported || !state.stt.recognition) {
      toast('Reconhecimento de voz não é suportado neste navegador. Use Chrome ou Edge, ou digite sua mensagem.', 'err', 5000);
      return;
    }
    if (state.stt.active) {
      try { state.stt.recognition.stop(); } catch (_) { setListeningUI(false); }
      return;
    }
    stopSpeaking();
    const input = $('#chatInput');
    let base = input ? input.value : '';
    if (base && !/\s$/.test(base)) base += ' ';
    state.stt.baseText = base;
    state.stt.finalText = '';
    state.stt.interimText = '';
    state.stt.lastError = null;
    try {
      state.stt.recognition.start();
      setListeningUI(true);
    } catch (err) {
      if (err && err.name === 'InvalidStateError') { setListeningUI(true); return; }
      setListeningUI(false);
      toast('Não foi possível iniciar o microfone agora. Tente novamente.', 'err');
    }
  }

  function stopListening(silent = false) {
    const rec = state.stt.recognition;
    if (!rec || !state.stt.active) return;
    try {
      if (silent) rec.abort(); else rec.stop();
    } catch (_) { /* ignorar */ }
    if (silent) {
      state.stt.baseText = '';
      state.stt.finalText = '';
      state.stt.interimText = '';
    }
    setListeningUI(false);
  }

  // ================================================================== IMAGENS
  function imageAlert(message, type = 'err') {
    const box = $('#imageAlert');
    if (!box) return;
    clearNode(box);
    box.className = 'image-alert' + (type === 'ok' ? ' is-ok' : type === 'warn' ? ' is-warn' : '');
    box.appendChild(icon(type === 'ok' ? 'check' : 'alert'));
    const span = make('span', '', message);
    box.appendChild(span);
    box.hidden = false;
  }

  function clearImageAlert() {
    const box = $('#imageAlert');
    if (!box) return;
    box.hidden = true;
    clearNode(box);
  }

  function setGenerateUI(loading) {
    const btn = $('#generateBtn');
    const label = $('#generateLabel');
    if (btn) btn.disabled = !!loading;
    if (label) {
      if (!label.dataset.idle) label.dataset.idle = label.textContent;
      label.textContent = loading ? 'Gerando…' : label.dataset.idle;
    }
  }

  function startProcessingTimer() {
    const el = $('#processingElapsed');
    state.processingStart = Date.now();
    if (el) el.textContent = 'Aguarde, isso pode levar até 2 minutos.';
    if (state.processingTimer) window.clearInterval(state.processingTimer);
    state.processingTimer = window.setInterval(() => {
      const secs = Math.round((Date.now() - state.processingStart) / 1000);
      if (el) el.textContent = 'Aguarde… ' + secs + 's. Isso pode levar até 2 minutos.';
    }, 1000);
  }

  function stopProcessingTimer() {
    if (state.processingTimer) { window.clearInterval(state.processingTimer); state.processingTimer = null; }
  }

  function updateImageCounter() {
    const input = $('#imagePrompt');
    const counter = $('#imageCharCount');
    if (!input || !counter) return;
    const max = limits().max_image_prompt_chars;
    counter.textContent = formatNumber(input.value.length) + ' / ' + formatNumber(max);
    counter.classList.toggle('is-over', input.value.length > max);
  }

  function renderImageResult(image) {
    state.lastImage = image;
    const result = $('#imageResult');
    const img = $('#resultImg');
    if (!result || !img) return;
    img.src = image.url;
    img.alt = 'Imagem gerada: ' + image.prompt;
    $('#resultPrompt').textContent = image.prompt;
    const metaParts = [];
    if (image.provider) metaParts.push(providerLabel(image.provider) + (image.model ? ' · ' + image.model : ''));
    if (image.latency_ms != null) metaParts.push(formatMs(image.latency_ms));
    if (image.size_bytes) metaParts.push(formatBytes(image.size_bytes));
    if (image.created_at_iso) metaParts.push(formatDateTime(image.created_at_iso));
    if (image.fallback_used) metaParts.push('fallback usado');
    $('#resultMeta').textContent = metaParts.join(' • ');
    const dl = $('#downloadBtn');
    if (dl) {
      dl.href = image.url + '?download=1';
      const ext = (image.mime || 'image/png').split('/')[1] || 'png';
      dl.setAttribute('download', 'jarvis-' + String(image.id).slice(0, 8) + '.' + ext);
    }
    result.hidden = false;
  }

  function galleryCard(image) {
    const card = make('div', 'gallery-card');
    card.dataset.id = image.id;
    const img = document.createElement('img');
    img.src = image.url;
    img.alt = image.prompt || 'Imagem gerada';
    img.loading = 'lazy';
    img.decoding = 'async';
    card.appendChild(img);
    const overlay = make('div', 'gallery-overlay');
    overlay.appendChild(make('span', 'gallery-prompt', image.prompt || ''));
    const actions = make('div', 'gallery-actions');
    const dl = document.createElement('a');
    dl.className = 'gallery-btn';
    dl.href = image.url + '?download=1';
    dl.setAttribute('download', 'jarvis-' + String(image.id).slice(0, 8) + '.png');
    dl.title = 'Baixar imagem';
    dl.setAttribute('aria-label', 'Baixar imagem');
    dl.appendChild(icon('download'));
    const del = make('button', 'gallery-btn');
    del.type = 'button';
    del.dataset.action = 'delete-image';
    del.dataset.id = image.id;
    del.title = 'Excluir imagem';
    del.setAttribute('aria-label', 'Excluir imagem');
    del.appendChild(icon('trash'));
    actions.appendChild(dl);
    actions.appendChild(del);
    overlay.appendChild(actions);
    card.appendChild(overlay);
    return card;
  }

  function renderGallery() {
    const box = $('#imageGallery');
    const hint = $('#galleryHint');
    if (!box) return;
    clearNode(box);
    if (hint) hint.textContent = state.images.length ? ('Mostrando ' + state.images.length + ' de até 24 imagens recentes') : '';
    if (!state.images.length) {
      box.appendChild(make('div', 'gallery-empty', 'Nenhuma imagem gerada ainda. Descreva uma cena acima e clique em “Gerar imagem”.'));
      return;
    }
    for (const image of state.images) box.appendChild(galleryCard(image));
  }

  async function loadImages() {
    const data = await api('/api/images', { timeout: 20000 });
    state.images = data.images || [];
    renderGallery();
  }

  async function submitImage(evt) {
    evt.preventDefault();
    if (state.generatingImage) return;
    const input = $('#imagePrompt');
    if (!input) return;
    const prompt = input.value.trim();
    const lim = limits();
    clearImageAlert();
    if (prompt.length < 3) {
      imageAlert('Descreva a imagem com pelo menos 3 caracteres.');
      input.focus();
      return;
    }
    if (prompt.length > lim.max_image_prompt_chars) {
      imageAlert('A descrição da imagem excede o limite de ' + formatNumber(lim.max_image_prompt_chars) + ' caracteres.');
      input.focus();
      return;
    }
    state.generatingImage = true;
    setGenerateUI(true);
    const processing = $('#imageProcessing');
    const result = $('#imageResult');
    if (result) result.hidden = true;
    if (processing) processing.hidden = false;
    startProcessingTimer();
    try {
      const data = await api('/api/images', { method: 'POST', body: { prompt }, timeout: 180000 });
      const image = data && data.image;
      if (!image) throw new Error('O servidor não retornou a imagem gerada.');
      state.images = [image, ...state.images.filter((x) => x.id !== image.id)].slice(0, 24);
      renderGallery();
      renderImageResult(image);
      if (result && result.scrollIntoView) {
        try { result.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); } catch (_) { /* ignorar */ }
      }
      loadStatus().catch(() => {});
    } catch (err) {
      if (err && err.status === 401) return;
      let message = friendlyError(err);
      if (err && err.retryAfter) message += ' Estimativa de liberação: ' + formatDuration(err.retryAfter) + '.';
      imageAlert(message);
      loadStatus().catch(() => {});
    } finally {
      state.generatingImage = false;
      stopProcessingTimer();
      if (processing) processing.hidden = true;
      setGenerateUI(false);
    }
  }

  async function deleteImage(id) {
    if (!id) return;
    if (!window.confirm('Excluir esta imagem? Essa ação não pode ser desfeita.')) return;
    try {
      await api('/api/images/' + encodeURIComponent(id), { method: 'DELETE', timeout: 15000 });
      state.images = state.images.filter((img) => img.id !== id);
      if (state.lastImage && state.lastImage.id === id) {
        state.lastImage = null;
        const result = $('#imageResult');
        if (result) result.hidden = true;
      }
      renderGallery();
      toast('Imagem excluída.', 'ok');
    } catch (err) {
      if (!(err && err.status === 401)) toast(friendlyError(err), 'err');
    }
  }

  // ================================================================== VÍDEOS
  const VIDEO_POLL_MS = 2500;
  const VIDEO_POLL_MAX_MS = 8 * 60 * 1000;
  const VIDEO_POLL_MAX_FAILURES = 8;
  const VIDEO_PROMPT_PLACEHOLDER = 'Ex.: Um barco de papel vermelho flutuando em um lago calmo ao nascer do sol, câmera lenta, cinematográfico';
  const VIDEO_CONTINUE_PLACEHOLDER = 'Ex.: O barco chega à margem e uma criança o recolhe enquanto o sol termina de nascer';
  // A história em cenas fica no próprio navegador (localStorage): sobrevive a recargas,
  // ao spin-down do Render Free e à troca de dia sem precisar de banco persistente no servidor.
  const VIDEO_STORY_PREFIX = 'jarvis.videoStory.v1:';
  const VIDEO_STORY_ID_RE = /^[a-f0-9]{16,32}$/;
  const VIDEO_FRAME_RE = /^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}$/;
  // Os mesmos limites do backend (VIDEO_STORY_FRAME_MAX_BYTES/CHARS em app/config.py).
  const VIDEO_FRAME_MAX_BYTES = 380 * 1024;
  const VIDEO_FRAME_MAX_CHARS = Math.floor(VIDEO_FRAME_MAX_BYTES * 4 / 3) + 512;
  // Conexão opcional da conta CLōD do usuário: a chave fica só no localStorage deste
  // navegador, escopada pela conta Google (ou "local"), e nunca é exibida de novo.
  const CLOD_KEY_PREFIX = 'jarvis.clodKey.v1:';
  // v2: a marca v1 era gravada pela versão antiga em qualquer erro de cota (inclusive sandbox/sem
  // saldo), não só quando o CLōD esgotava a cota grátis do dia; por isso ela é ignorada e removida.
  const CLOD_EXHAUSTED_PREFIX = 'jarvis.clodExhausted.v2:';
  const CLOD_EXHAUSTED_LEGACY_PREFIX = 'jarvis.clodExhausted.v1:';
  const SERVER_EXHAUSTED_PREFIX = 'jarvis.serverVideoExhausted.v1:';
  const CLOD_KEY_MIN_CHARS = 16;
  const CLOD_KEY_MAX_CHARS = 1024;

  function newVideoStoryId() {
    const bytes = new Uint8Array(16);
    if (window.crypto && typeof window.crypto.getRandomValues === 'function') {
      window.crypto.getRandomValues(bytes);
    } else {
      for (let i = 0; i < bytes.length; i += 1) bytes[i] = Math.floor(Math.random() * 256);
    }
    return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  }

  function videoStoryTitle(prompt) {
    const clean = String(prompt || '').replace(/\s+/g, ' ').trim();
    if (clean.length <= 64) return clean;
    return clean.slice(0, 63).trimEnd() + '…';
  }

  function normalizeVideoStory(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const id = String(raw.id || '').toLowerCase();
    if (!VIDEO_STORY_ID_RE.test(id)) return null;
    const title = String(raw.title || '').replace(/\s+/g, ' ').trim().slice(0, 80);
    if (!title) return null;
    const sceneCount = Number(raw.sceneCount);
    if (!Number.isInteger(sceneCount) || sceneCount < 1 || sceneCount > 999) return null;
    const lastPrompt = String(raw.lastPrompt || '').replace(/\s+/g, ' ').trim().slice(0, 1000);
    let frame = typeof raw.frame === 'string' ? raw.frame : null;
    if (frame && (frame.length > VIDEO_FRAME_MAX_CHARS || !VIDEO_FRAME_RE.test(frame))) frame = null;
    return { id, title, sceneCount, lastPrompt, frame, updatedAt: Number(raw.updatedAt) || 0 };
  }

  function videoStoryStorageKey() {
    const account = state.auth && state.auth.account;
    const email = account && account.email ? String(account.email).trim().toLowerCase() : '';
    return VIDEO_STORY_PREFIX + (email || 'local');
  }

  function loadVideoStory() {
    state.videoStoryOwnerKey = videoStoryStorageKey();
    let story = null;
    try {
      const raw = window.localStorage.getItem(state.videoStoryOwnerKey);
      if (raw) story = normalizeVideoStory(JSON.parse(raw));
    } catch (_) { story = null; }
    state.videoStory = story;
    state.videoStoryMode = story ? 'continue' : 'new';
    state.videoStorySaved = 'ok';
    state.videoSubmission = null;
    renderVideoStory();
  }

  function persistVideoStory() {
    const key = state.videoStoryOwnerKey || videoStoryStorageKey();
    const story = state.videoStory;
    if (!story) {
      try { window.localStorage.removeItem(key); } catch (_) { /* ignorar */ }
      return 'ok';
    }
    try {
      window.localStorage.setItem(key, JSON.stringify(story));
      return 'ok';
    } catch (_) {
      // Sem espaço para o quadro: preserva ao menos os metadados da história.
      if (story.frame) {
        try {
          window.localStorage.setItem(key, JSON.stringify(Object.assign({}, story, { frame: null })));
          return 'partial';
        } catch (_e) { /* armazenamento indisponível */ }
      }
      return 'none';
    }
  }

  // ------------------------------------------------------------------ conta CLōD do usuário
  function normalizeClodKey(value) {
    if (typeof value !== 'string') return null;
    const key = value.trim();
    if (key.length < CLOD_KEY_MIN_CHARS || key.length > CLOD_KEY_MAX_CHARS) return null;
    for (let i = 0; i < key.length; i += 1) {
      const code = key.charCodeAt(i);
      if (code < 0x21 || code > 0x7e) return null;
    }
    return key;
  }

  function clodOwnerSuffix() {
    const account = state.auth && state.auth.account;
    const email = account && account.email ? String(account.email).trim().toLowerCase() : '';
    return email || 'local';
  }

  function clodKeyStorageKey() {
    return CLOD_KEY_PREFIX + clodOwnerSuffix();
  }

  function clodExhaustedStorageKey() {
    return CLOD_EXHAUSTED_PREFIX + clodOwnerSuffix();
  }

  function utcDateKey() {
    return new Date().toISOString().slice(0, 10);
  }

  function clodExhaustedToday() {
    return !!state.clodExhausted && state.clodExhausted === utcDateKey();
  }

  function setClodExhausted(value) {
    state.clodExhausted = value ? utcDateKey() : '';
    const storageKey = state.clodExhaustedOwnerKey || clodExhaustedStorageKey();
    try {
      if (value) window.localStorage.setItem(storageKey, state.clodExhausted);
      else window.localStorage.removeItem(storageKey);
    } catch (_) { /* armazenamento indisponível: vale só para esta página */ }
  }

  function serverExhaustedStorageKey() {
    return SERVER_EXHAUSTED_PREFIX + clodOwnerSuffix();
  }

  function serverExhaustedToday() {
    const v = state.status && state.status.video ? state.status.video : null;
    if (v && v.server_exhausted_today) return true;
    return !!state.serverExhausted && state.serverExhausted === utcDateKey();
  }

  function setServerExhausted(value) {
    state.serverExhausted = value ? utcDateKey() : '';
    const storageKey = state.serverExhaustedOwnerKey || serverExhaustedStorageKey();
    try {
      if (value) window.localStorage.setItem(storageKey, state.serverExhausted);
      else window.localStorage.removeItem(storageKey);
    } catch (_) { /* armazenamento indisponível: vale só para esta página */ }
  }

  function setClodNotice(message, type = 'err') {
    state.clodNotice = message ? { message, type } : null;
    renderClodAlert();
  }

  function renderClodAlert() {
    const box = $('#clodAlert');
    if (!box) return;
    const notice = state.clodNotice;
    clearNode(box);
    if (!notice || !notice.message) { box.hidden = true; box.className = 'image-alert'; return; }
    box.className = 'image-alert' + (notice.type === 'ok' ? ' is-ok' : notice.type === 'warn' ? ' is-warn' : '');
    box.appendChild(icon(notice.type === 'ok' ? 'check' : 'alert'));
    box.appendChild(make('span', '', notice.message));
    box.hidden = false;
  }

  function renderClodBox() {
    const box = $('#videoClodBox');
    if (!box) return;
    const v = state.status && state.status.video ? state.status.video : null;
    // Sem base URL/modelo do CLōD no servidor não há como gerar com a chave do usuário.
    const supported = !v || v.own_key_supported !== false;
    box.hidden = !supported;
    if (!supported) { renderClodAlert(); return; }
    const connected = !!state.clodKey;
    const stateEl = $('#clodState');
    if (stateEl) {
      stateEl.textContent = connected ? 'Conectada' : 'Não conectada';
      stateEl.classList.toggle('is-on', connected);
    }
    const connectedBox = $('#clodConnected');
    if (connectedBox) connectedBox.hidden = !connected;
    const savedNote = $('#clodSavedNote');
    if (savedNote) {
      savedNote.hidden = !connected;
      savedNote.textContent = connected
        ? 'Chave salva somente neste navegador. Para usar em outro dispositivo ou navegador, conecte novamente lá.'
        : '';
    }
    const form = $('#clodForm');
    if (form) form.hidden = connected && !state.clodOpen;
    const changeBtn = $('#clodChangeBtn');
    if (changeBtn) {
      changeBtn.hidden = !(connected && !state.clodOpen);
      changeBtn.disabled = !!state.clodSaving;
    }
    const disconnectBtn = $('#clodDisconnectBtn');
    if (disconnectBtn) {
      disconnectBtn.hidden = !connected;
      disconnectBtn.disabled = !!state.clodSaving;
    }
    const cancelBtn = $('#clodCancelBtn');
    if (cancelBtn) cancelBtn.hidden = !(connected && state.clodOpen);
    const input = $('#clodKeyInput');
    const connectBtn = $('#clodConnectBtn');
    const connectLabel = $('#clodConnectLabel');
    if (input) input.disabled = !!state.clodSaving;
    if (connectBtn) connectBtn.disabled = !!state.clodSaving;
    if (connectLabel) {
      connectLabel.textContent = state.clodSaving
        ? 'Conectando…'
        : (connected && state.clodOpen ? 'Trocar e conectar' : 'Conectar');
    }
    renderClodAlert();
  }

  function forgetClodConnection() {
    state.clodKey = '';
    state.clodKeyOwnerKey = '';
    state.clodExhausted = '';
    state.clodExhaustedOwnerKey = '';
    state.serverExhausted = '';
    state.serverExhaustedOwnerKey = '';
    state.clodOpen = false;
    state.clodSaving = false;
    state.clodNotice = null;
    const input = $('#clodKeyInput');
    if (input) input.value = '';
  }

  function loadClodConnection() {
    state.clodKeyOwnerKey = clodKeyStorageKey();
    state.clodExhaustedOwnerKey = clodExhaustedStorageKey();
    state.serverExhaustedOwnerKey = serverExhaustedStorageKey();
    try { window.localStorage.removeItem(CLOD_EXHAUSTED_LEGACY_PREFIX + clodOwnerSuffix()); } catch (_) { /* ignorar */ }
    let key = '';
    let exhausted = '';
    let serverExhausted = '';
    try {
      const raw = window.localStorage.getItem(state.clodKeyOwnerKey);
      const normalized = normalizeClodKey(raw);
      if (normalized) key = normalized;
    } catch (_) { key = ''; }
    try {
      const rawExhausted = window.localStorage.getItem(state.clodExhaustedOwnerKey);
      // A marca vale só para o dia UTC em que foi gravada (a cota do CLōD renova à meia-noite UTC).
      if (rawExhausted && rawExhausted === utcDateKey()) exhausted = rawExhausted;
    } catch (_) { exhausted = ''; }
    try {
      const rawServer = window.localStorage.getItem(state.serverExhaustedOwnerKey);
      if (rawServer && rawServer === utcDateKey()) serverExhausted = rawServer;
    } catch (_) { serverExhausted = ''; }
    state.clodKey = key;
    state.clodExhausted = key ? exhausted : '';
    state.serverExhausted = serverExhausted;
    state.clodOpen = false;
    state.clodSaving = false;
    state.clodNotice = null;
    const input = $('#clodKeyInput');
    if (input) input.value = '';
    renderVideoEngine();
  }

  function persistClodKey(key) {
    const storageKey = state.clodKeyOwnerKey || clodKeyStorageKey();
    try { window.localStorage.setItem(storageKey, key); return true; } catch (_) { return false; }
  }

  function startClodChange() {
    if (state.clodSaving) return;
    state.clodOpen = true;
    state.clodNotice = null;
    const input = $('#clodKeyInput');
    if (input) input.value = '';
    renderClodBox();
    if (input) { try { input.focus(); } catch (_) { /* ignorar */ } }
  }

  function cancelClodChange() {
    if (state.clodSaving) return;
    state.clodOpen = false;
    state.clodNotice = null;
    const input = $('#clodKeyInput');
    if (input) input.value = '';
    renderClodBox();
  }

  function disconnectClod() {
    if (state.clodSaving) return;
    const storageKey = state.clodKeyOwnerKey || clodKeyStorageKey();
    let removed = true;
    try { window.localStorage.removeItem(storageKey); } catch (_) { removed = false; }
    setClodExhausted(false);
    state.clodKey = '';
    state.clodOpen = false;
    const input = $('#clodKeyInput');
    if (input) input.value = '';
    setClodNotice(removed
      ? 'Conta CLōD desconectada deste navegador. A chave salva aqui foi removida.'
      : 'Conta CLōD desconectada desta sessão, mas não foi possível apagar a chave do armazenamento deste navegador.', removed ? 'ok' : 'warn');
    renderVideoEngine();
    renderVideoGallery();
    toast('Conta CLōD desconectada.', 'ok');
    loadStatus().catch(() => {});
  }

  async function submitClodKey() {
    if (state.clodSaving) return;
    const input = $('#clodKeyInput');
    if (!input) return;
    const key = normalizeClodKey(input.value);
    if (!key) {
      setClodNotice('Cole a chave de API completa do CLōD, sem espaços (gerada em app.clod.io/user/api-keys).', 'err');
      try { input.focus(); } catch (_) { /* ignorar */ }
      return;
    }
    state.clodSaving = true;
    state.clodNotice = null;
    renderClodBox();
    try {
      await api('/api/videos/clod/validate', { method: 'POST', body: { api_key: key }, timeout: 25000 });
      state.clodKey = key;
      state.clodOpen = false;
      // Conectar (ou trocar) a chave limpa a marca de cota esgotada do dia: a nova chave pode
      // ser de outra conta CLōD (ou a conta pode ter ganhado créditos).
      setClodExhausted(false);
      const saved = persistClodKey(key);
      input.value = '';
      state.clodSaving = false;
      const perDay = Number(state.status && state.status.video && state.status.video.daily_per_user) || 3;
      setClodNotice(saved
        ? 'Conta CLōD conectada! Seus vídeos agora usam a cota gratuita da sua conta CLōD (' + formatNumber(perDay) + ' vídeos grátis por dia por usuário CLōD; gerar outra chave na mesma conta não renova a cota).'
        : 'Conta CLōD conectada, mas este navegador não permitiu salvar a chave: ela vale só até você fechar ou recarregar a página.', saved ? 'ok' : 'warn');
      clearVideoAlert();
      renderVideoEngine();
      renderVideoGallery();
      toast('Conta CLōD conectada.', 'ok');
      loadStatus().catch(() => {});
    } catch (err) {
      state.clodSaving = false;
      renderClodBox();
      if (err && err.status === 401) return;
      let message = friendlyError(err);
      if (err && err.retryAfter) message += ' Estimativa de liberação: ' + formatDuration(err.retryAfter) + '.';
      setClodNotice(message, err && err.code === 'rate_limited' ? 'warn' : 'err');
      try { input.focus(); } catch (_) { /* ignorar */ }
    }
  }

  function videoQuotaRemaining() {
    const v = state.status && state.status.video ? state.status.video : null;
    if (!v) return null;
    if (state.clodKey && v.own_key_supported) {
      // A cota real é da conta CLōD e só o CLōD sabe quantos vídeos já foram usados por ela;
      // o contador local é por chave e não deve bloquear nem mostrar "esgotado" sem o CLōD avisar.
      return clodExhaustedToday() ? 0 : null;
    }
    if (serverExhaustedToday()) return 0;
    if (v.enabled === false) return 0;
    return Math.max(0, Math.min(Number(v.remaining_user) || 0, Number(v.remaining_global) || 0));
  }

  function videoGenerateLabelText() {
    if (state.generatingVideo) return 'Gerando vídeo…';
    const story = state.videoStory;
    if (story && state.videoStoryMode === 'continue') {
      return 'Continuar história (cena ' + Math.min(999, story.sceneCount + 1) + ')';
    }
    if (story) return 'Começar nova história (5 s)';
    return 'Gerar vídeo (5 s)';
  }

  function setVideoStoryMode(mode) {
    if (state.generatingVideo) return;
    const next = mode === 'continue' && state.videoStory ? 'continue' : 'new';
    if (next === state.videoStoryMode) return;
    state.videoStoryMode = next;
    clearVideoAlert();
    renderVideoStory();
  }

  function renderVideoStory() {
    const story = state.videoStory;
    const mode = state.videoStoryMode;
    const box = $('#videoStoryBox');
    const input = $('#videoPrompt');
    const label = $('#videoPromptLabel');
    const hint = $('#videoStoryHint');
    const quotaNote = $('#videoStoryQuota');
    const remaining = videoQuotaRemaining();
    const hasStory = !!story;

    if (box) box.hidden = !hasStory;
    if (hasStory) {
      const titleNode = $('#videoStoryTitle');
      if (titleNode) titleNode.textContent = story.title;
      const scenesNode = $('#videoStoryScenes');
      if (scenesNode) scenesNode.textContent = story.sceneCount === 1 ? '1 cena concluída' : story.sceneCount + ' cenas concluídas';
      const lastNode = $('#videoStoryLast');
      if (lastNode) lastNode.textContent = story.lastPrompt ? ('Última cena: “' + story.lastPrompt + '”') : '';
      const thumb = $('#videoStoryThumb');
      const frameImg = $('#videoStoryFrame');
      if (thumb && frameImg) {
        if (story.frame) {
          if (frameImg.getAttribute('src') !== story.frame) frameImg.src = story.frame;
          thumb.hidden = false;
        } else {
          frameImg.removeAttribute('src');
          thumb.hidden = true;
        }
      }
      const continueBtn = $('#videoStoryContinueBtn');
      const newBtn = $('#videoStoryNewBtn');
      const continueSub = $('#videoStoryContinueSub');
      if (continueSub) {
        const nextScene = Math.min(999, story.sceneCount + 1);
        continueSub.textContent = 'Cena ' + nextScene + (story.frame ? ' · a partir do último quadro' : ' · pelo texto da cena anterior');
      }
      const activeMode = mode === 'continue' ? 'continue' : 'new';
      if (continueBtn) {
        continueBtn.disabled = state.generatingVideo;
        continueBtn.classList.toggle('is-active', activeMode === 'continue');
        continueBtn.setAttribute('aria-pressed', activeMode === 'continue' ? 'true' : 'false');
      }
      if (newBtn) {
        newBtn.disabled = state.generatingVideo;
        newBtn.classList.toggle('is-active', activeMode === 'new');
        newBtn.setAttribute('aria-pressed', activeMode === 'new' ? 'true' : 'false');
      }
      if (quotaNote) {
        const parts = [];
        if (remaining !== null && remaining <= 0) {
          parts.push('Os vídeos grátis de hoje já foram usados. A história fica salva neste navegador para você continuar ou começar do zero depois da meia-noite (UTC).');
        }
        if (state.videoStorySaved === 'partial') {
          parts.push('O último quadro não coube no armazenamento deste navegador; a próxima cena continua pela descrição da cena anterior.');
        } else if (state.videoStorySaved === 'none') {
          parts.push('Este navegador não permitiu salvar a história: ela vale só até você fechar a página.');
        }
        quotaNote.textContent = parts.join(' ');
        quotaNote.hidden = parts.length === 0;
      }
    }

    const continueMode = hasStory && mode === 'continue';
    if (label) {
      if (continueMode) label.textContent = 'Próxima cena (cena ' + Math.min(999, story.sceneCount + 1) + ')';
      else if (hasStory) label.textContent = 'Primeira cena da nova história';
      else label.textContent = 'Descrição do vídeo';
    }
    if (input) input.placeholder = continueMode ? VIDEO_CONTINUE_PLACEHOLDER : VIDEO_PROMPT_PLACEHOLDER;
    if (hint) {
      let text = '';
      if (continueMode) {
        const nextScene = Math.min(999, story.sceneCount + 1);
        text = story.frame
          ? 'A cena ' + nextScene + ' vai continuar a partir do último quadro da cena ' + story.sceneCount + ', mantendo personagens, cenário e estilo.'
          : 'A cena ' + nextScene + ' vai continuar a partir da descrição da cena ' + story.sceneCount + ' (o último quadro não está disponível neste navegador).';
      } else if (hasStory) {
        text = 'A nova história substitui “' + story.title + '” quando o primeiro vídeo dela ficar pronto.';
      }
      hint.textContent = text;
      hint.hidden = !text;
    }
    updateVideoFormState();
  }

  function videoModelLabel(model) {
    if (!model) return '';
    if (String(model).includes('ltx-2p5')) return 'LTX 2.5';
    return String(model);
  }

  function videoFileName(video) {
    return 'jarvis-' + String(video.id).slice(0, 8) + '.mp4';
  }

  function videoMetaText(video) {
    const parts = [];
    if (video.provider) parts.push(providerLabel(video.provider) + (video.model ? ' · ' + videoModelLabel(video.model) : ''));
    if (video.width && video.height) parts.push(video.width + '×' + video.height);
    const secs = Number(video.duration_seconds || video.seconds) || 0;
    if (secs > 0) parts.push(formatNumber(secs) + ' s');
    if (video.latency_ms != null) parts.push(formatMs(video.latency_ms));
    if (video.size_bytes) parts.push(formatBytes(video.size_bytes));
    if (video.created_at_iso) parts.push(formatDateTime(video.created_at_iso));
    return parts.join(' • ');
  }

  function videoAlert(message, type = 'err') {
    const box = $('#videoAlert');
    if (!box) return;
    clearNode(box);
    box.className = 'image-alert' + (type === 'ok' ? ' is-ok' : type === 'warn' ? ' is-warn' : '');
    box.appendChild(icon(type === 'ok' ? 'check' : 'alert'));
    box.appendChild(make('span', '', message));
    box.hidden = false;
  }

  function clearVideoAlert() {
    const box = $('#videoAlert');
    if (!box) return;
    box.hidden = true;
    clearNode(box);
  }

  function updateVideoCounter() {
    const input = $('#videoPrompt');
    const counter = $('#videoCharCount');
    if (!input || !counter) return;
    const max = limits().max_video_prompt_chars;
    counter.textContent = formatNumber(input.value.length) + ' / ' + formatNumber(max);
    counter.classList.toggle('is-over', input.value.length > max);
  }

  function updateVideoFormState() {
    const btn = $('#videoGenerateBtn');
    const label = $('#videoGenerateLabel');
    if (!btn) return;
    const v = state.status && state.status.video ? state.status.video : null;
    let blocked = false;
    if (v) {
      if (state.clodKey) {
        // Conectado à conta CLōD: vale a cota da conta, independente da cota do servidor.
        // Não bloqueia pelo contador local (que é por chave): o CLōD é quem sabe se a conta
        // já usou os 3 vídeos grátis do dia, e o backend devolve a mensagem certa ao tentar.
        if (v.own_key_supported === false) blocked = true;
        else if (clodExhaustedToday()) blocked = true;
      } else if (v.enabled === false) {
        blocked = true;
      } else if (serverExhaustedToday()) {
        blocked = true;
      } else if ((Number(v.remaining_global) || 0) <= 0 || (Number(v.remaining_user) || 0) <= 0) {
        blocked = true;
      }
    }
    const story = state.videoStory;
    if (story && state.videoStoryMode === 'continue' && story.sceneCount >= 999) blocked = true;
    btn.disabled = !!state.generatingVideo || blocked;
    if (label) label.textContent = videoGenerateLabelText();
  }

  function addQuotaRow(parent, label, value, max) {
    const row = make('div', 'engine-row');
    row.appendChild(make('span', '', label));
    row.appendChild(make('span', 'mono', formatNumber(value || 0) + ' / ' + formatNumber(max || 0)));
    parent.appendChild(row);
    parent.appendChild(bar(value || 0, max || 0));
  }

  function renderVideoEngine() {
    renderClodBox();
    const box = $('#videoEngine');
    const note = $('#videoQuotaNote');
    if (!state.status) return;
    const v = state.status.video || null;
    const svc = state.status.services && state.status.services.video ? state.status.services.video : null;
    const serverEnabled = !!(v && v.enabled);
    const ownSupported = !!(v && v.own_key_supported);
    // Conectado + suportado: vale a cota da conta CLōD do usuário (3/dia, sem cota global).
    const own = !!state.clodKey && ownSupported;
    const available = own || serverEnabled;
    const ownExhausted = own && clodExhaustedToday();
    const serverExhausted = !own && serverExhaustedToday();
    const serverRemaining = v ? Math.max(0, Math.min(Number(v.remaining_user) || 0, Number(v.remaining_global) || 0)) : 0;
    if (note) {
      if (own) {
        if (ownExhausted) note.textContent = 'Sua conta CLōD: cota grátis de hoje esgotada · renova à meia-noite (UTC).';
        else note.textContent = 'Sua conta CLōD: até 3 vídeos grátis por dia por usuário CLōD (renova à meia-noite UTC).';
      } else if (state.clodKey && !ownSupported) {
        note.textContent = 'Conexão de conta CLōD indisponível neste servidor agora.';
      } else if (!serverEnabled) {
        note.textContent = ownSupported
          ? 'Cota do servidor indisponível — conecte sua conta CLōD para gerar vídeos.'
          : 'Serviço de vídeo não configurado neste servidor.';
      } else if (serverExhausted) {
        note.textContent = 'Cota grátis de hoje do servidor esgotada no CLōD · renova à meia-noite (UTC).';
      } else if (serverRemaining <= 0) {
        note.textContent = 'Cota grátis de hoje esgotada · renova à meia-noite (UTC).';
      } else {
        note.textContent = 'Grátis hoje: ' + formatNumber(serverRemaining) + ' de ' + formatNumber(v.daily_global) + ' restante(s) no servidor.';
      }
    }
    if (box) {
      clearNode(box);
      box.appendChild(make('span', 'eyebrow', 'Serviço de vídeo'));
      const row = make('div', 'engine-row');
      const label = available
        ? ('CLōD · ' + videoModelLabel(v.model || 'LTX 2.5') + ' · ' + formatNumber(v.seconds) + ' s com áudio')
        : 'CLōD';
      row.appendChild(make('span', '', label));
      if (available) {
        // Com a chave própria validada, o estado do serviço é o da conexão do usuário
        // (o estado "not_configured"/"degraded" do servidor não se aplica).
        const stateKey = own ? 'ok' : (svc ? svc.state : 'ok');
        const [text, cls] = stateLabel(stateKey);
        row.appendChild(make('span', 'tag ' + cls, text));
      } else {
        row.appendChild(make('span', 'tag', 'Não configurado'));
      }
      box.appendChild(row);
      if (!available) {
        box.appendChild(make('p', 'help', ownSupported
          ? 'O servidor está sem cota compartilhada de vídeos agora. Conecte sua conta CLōD gratuita acima para usar os seus 3 vídeos grátis por dia.'
          : 'A geração de vídeos não está disponível neste servidor. O proprietário precisa configurar a chave do serviço de vídeo no servidor (variável CLOD_API_KEY).'));
      } else {
        if (own) {
          if (ownExhausted) {
            // O CLōD recusou a cota grátis do dia desta conta (pode ter sido usada fora do JARVIS,
            // em outra chave da mesma conta, ou ser a mesma conta CLōD do servidor).
            box.appendChild(make('p', 'help', 'O CLōD informou que a cota grátis de hoje da sua conta já foi usada (ou a conta está sem créditos). São 3 vídeos grátis por dia por usuário CLōD, renovados à meia-noite UTC; gerar outra chave na mesma conta não renova a cota. Para gerar agora, use outra conta CLōD (outro e-mail/login que ainda não tenha usado os vídeos de hoje) ou adicione créditos em app.clod.io e toque em “Trocar chave” para reconectar.'));
          } else {
            box.appendChild(make('p', 'help', 'Você está usando a cota gratuita da sua conta CLōD: 3 vídeos grátis por dia por usuário CLōD (renovados à meia-noite UTC), controlados pelo CLōD. A cota compartilhada do servidor não é consumida; gerar outra chave na mesma conta não renova a cota.'));
          }
        } else if (serverExhausted) {
          // O CLōD recusou a cota grátis do dia da conta do servidor; o contador local pode
          // estar zerado por reinício/deploy (SQLite efêmero), então não mostrar 3/3 enganoso.
          box.appendChild(make('p', 'help', 'O CLōD informou que a cota grátis de hoje da conta do servidor já foi usada. O limite é renovado à meia-noite (UTC). Para gerar agora, conecte sua conta CLōD gratuita acima.'));
        } else {
          addQuotaRow(box, 'Seus vídeos hoje', v.user_today, v.daily_per_user);
          addQuotaRow(box, 'Cota grátis do servidor hoje', v.global_today, v.daily_global);
        }
        if (v.resets_at_utc) {
          box.appendChild(make('p', 'help', 'Renova em ' + formatDateTime(v.resets_at_utc) + ' (meia-noite UTC).'));
        }
        if (!own && !serverExhausted && svc && svc.state === 'degraded') {
          box.appendChild(make('p', 'provider-note', 'A última geração falhou. Ao gerar novamente, uma nova tentativa é feita no serviço.'));
        }
        if (ownSupported && !state.clodKey) {
          box.appendChild(make('p', 'help', 'Quer 3 vídeos grátis por dia só para você? Conecte sua conta CLōD no formulário.'));
        }
      }
    }
    renderVideoStory();
  }

  function renderVideoResult(video) {
    state.lastVideo = video;
    const result = $('#videoResult');
    const player = $('#videoPlayer');
    if (!result || !player) return;
    if (player.getAttribute('data-video-id') !== video.id) {
      try { player.pause(); } catch (_) { /* ignorar */ }
      player.setAttribute('data-video-id', video.id);
      player.src = video.url;
      try { player.load(); } catch (_) { /* ignorar */ }
    }
    player.setAttribute('aria-label', 'Vídeo gerado: ' + (video.prompt || ''));
    const promptNode = $('#videoResultPrompt');
    if (promptNode) promptNode.textContent = video.prompt || '';
    const metaNode = $('#videoResultMeta');
    if (metaNode) metaNode.textContent = videoMetaText(video);
    const storyNode = $('#videoResultStory');
    if (storyNode) {
      if (video.story_id) {
        const title = video.story_title || 'Sua história';
        const scene = Number(video.scene_number) || 1;
        storyNode.textContent = 'História “' + title + '” · cena ' + scene + (video.continued ? ' · continuação' : ' · início');
        storyNode.hidden = false;
      } else {
        storyNode.hidden = true;
        storyNode.textContent = '';
      }
    }
    const dl = $('#videoDownloadBtn');
    if (dl) {
      dl.href = video.url + '?download=1';
      dl.setAttribute('download', videoFileName(video));
    }
    result.hidden = false;
  }

  function resetVideoPlayer() {
    const player = $('#videoPlayer');
    if (!player) return;
    try { player.pause(); } catch (_) { /* ignorar */ }
    player.removeAttribute('src');
    player.removeAttribute('data-video-id');
    try { player.load(); } catch (_) { /* ignorar */ }
  }

  function galleryVideoCard(video) {
    const card = make('div', 'gallery-card video-card');
    card.dataset.id = video.id;
    const preview = document.createElement('video');
    preview.className = 'video-preview';
    preview.src = video.url + '#t=0.1';
    preview.muted = true;
    preview.defaultMuted = true;
    preview.playsInline = true;
    preview.preload = 'metadata';
    preview.setAttribute('muted', '');
    preview.setAttribute('playsinline', '');
    preview.setAttribute('tabindex', '-1');
    preview.setAttribute('aria-hidden', 'true');
    card.appendChild(preview);
    const open = make('button', 'video-open');
    open.type = 'button';
    open.dataset.action = 'open-video';
    open.dataset.id = video.id;
    open.title = 'Assistir vídeo';
    open.setAttribute('aria-label', 'Assistir vídeo gerado: ' + (video.prompt || ''));
    const badge = make('span', 'video-play-badge');
    badge.appendChild(icon('play', 'icon-solid'));
    open.appendChild(badge);
    card.appendChild(open);
    const overlay = make('div', 'gallery-overlay');
    const caption = make('div', 'gallery-caption');
    if (video.story_id && video.scene_number) {
      caption.appendChild(make('span', 'video-scene-tag', 'Cena ' + video.scene_number + (video.continued ? ' · continuação' : '')));
    }
    caption.appendChild(make('span', 'gallery-prompt', video.prompt || ''));
    overlay.appendChild(caption);
    const actions = make('div', 'gallery-actions');
    const dl = document.createElement('a');
    dl.className = 'gallery-btn';
    dl.href = video.url + '?download=1';
    dl.setAttribute('download', videoFileName(video));
    dl.title = 'Baixar vídeo';
    dl.setAttribute('aria-label', 'Baixar vídeo');
    dl.appendChild(icon('download'));
    const del = make('button', 'gallery-btn');
    del.type = 'button';
    del.dataset.action = 'delete-video';
    del.dataset.id = video.id;
    del.title = 'Excluir vídeo';
    del.setAttribute('aria-label', 'Excluir vídeo');
    del.appendChild(icon('trash'));
    actions.appendChild(dl);
    actions.appendChild(del);
    overlay.appendChild(actions);
    card.appendChild(overlay);
    return card;
  }

  function activeVideoCard(video) {
    const card = make('div', 'gallery-card video-card is-processing');
    card.dataset.id = video.id;
    const shimmer = make('div', 'shimmer');
    shimmer.setAttribute('aria-hidden', 'true');
    card.appendChild(shimmer);
    const info = make('div', 'video-progress-info');
    const label = video.status === 'queued'
      ? 'Na fila…'
      : 'Gerando vídeo… ' + Math.max(0, Math.min(99, Number(video.progress) || 0)) + '%';
    info.appendChild(make('span', 'video-progress-label', label));
    info.appendChild(make('span', 'video-progress-prompt', video.prompt || ''));
    card.appendChild(info);
    return card;
  }

  function renderVideoGallery() {
    const box = $('#videoGallery');
    const hint = $('#videoGalleryHint');
    if (!box) return;
    clearNode(box);
    if (hint) hint.textContent = state.videos.length ? ('Mostrando ' + state.videos.length + ' de até 24 vídeos recentes') : '';
    if (!state.videos.length) {
      box.appendChild(make('div', 'gallery-empty', state.clodKey
        ? 'Nenhum vídeo gerado ainda neste servidor. Descreva uma cena acima e clique no botão para gerar — a cota é da sua conta CLōD (até 3 vídeos grátis por dia por usuário CLōD).'
        : 'Nenhum vídeo gerado ainda neste servidor. Descreva uma cena acima e clique no botão para gerar — são até 3 vídeos grátis por dia no servidor.'));
      return;
    }
    for (const video of state.videos) {
      box.appendChild(video.status === 'ok' ? galleryVideoCard(video) : activeVideoCard(video));
    }
  }

  function mergeVideo(video) {
    if (!video || !video.id) return;
    const idx = state.videos.findIndex((v) => v.id === video.id);
    if (video.status === 'failed') {
      if (idx >= 0) state.videos.splice(idx, 1);
    } else if (idx >= 0) {
      state.videos[idx] = Object.assign({}, state.videos[idx], video);
    } else {
      state.videos.unshift(video);
    }
    state.videos = state.videos.slice(0, 24);
    renderVideoGallery();
  }

  function updateVideoProcessingProgress(video) {
    const title = $('#videoProcessingTitle');
    if (!title) return;
    const status = video && video.status;
    if (status === 'queued') { title.textContent = 'Preparando o vídeo…'; return; }
    const progress = Math.max(0, Math.min(99, Number(video && video.progress) || 0));
    title.textContent = progress > 0 ? 'Gerando vídeo… ' + progress + '%' : 'Gerando vídeo…';
  }

  function showVideoProcessing(video) {
    const processing = $('#videoProcessing');
    const result = $('#videoResult');
    if (result) result.hidden = true;
    if (processing) processing.hidden = false;
    updateVideoProcessingProgress(video || { status: 'queued', progress: 0 });
    state.videoProcessingStart = Date.now();
    const el = $('#videoProcessingElapsed');
    if (el) el.textContent = 'Aguarde, isso pode levar cerca de 1 minuto.';
    if (state.videoProcessingTimer) window.clearInterval(state.videoProcessingTimer);
    state.videoProcessingTimer = window.setInterval(() => {
      const secs = Math.max(0, Math.round((Date.now() - state.videoProcessingStart) / 1000));
      const node = $('#videoProcessingElapsed');
      if (node) node.textContent = 'Aguarde… ' + secs + 's. A geração leva em média 1 minuto.';
    }, 1000);
  }

  function stopVideoProcessingUI() {
    if (state.videoProcessingTimer) { window.clearInterval(state.videoProcessingTimer); state.videoProcessingTimer = null; }
    const processing = $('#videoProcessing');
    if (processing) processing.hidden = true;
  }

  function stopVideoPolling() {
    state.videoPollToken += 1;
    if (state.videoPollTimer) { window.clearTimeout(state.videoPollTimer); state.videoPollTimer = null; }
    state.activeVideoId = null;
  }

  function scheduleVideoPoll(id, token, delay) {
    if (token !== state.videoPollToken) return;
    if (state.videoPollTimer) window.clearTimeout(state.videoPollTimer);
    state.videoPollTimer = window.setTimeout(() => {
      state.videoPollTimer = null;
      pollVideoOnce(id, token);
    }, Math.max(0, delay));
  }

  function startVideoPolling(video) {
    if (!video || !video.id) return;
    stopVideoPolling();
    const token = state.videoPollToken + 1;
    state.videoPollToken = token;
    state.activeVideoId = video.id;
    state.generatingVideo = true;
    state.videoPollFailures = 0;
    state.videoPollStartedAt = Date.now();
    state.videoPollTimer = null;
    showVideoProcessing(video);
    renderVideoStory();
    pollVideoOnce(video.id, token);
  }

  function fetchVideoFrame(url) {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 12000);
    return fetch(url, { credentials: 'same-origin', signal: controller.signal })
      .then((res) => (res.ok ? res.blob() : null))
      .then((blob) => {
        if (!blob || !blob.size || blob.size > VIDEO_FRAME_MAX_BYTES) return null;
        if (blob.type && blob.type.indexOf('image/') !== 0) return null;
        return new Promise((resolve) => {
          const reader = new FileReader();
          reader.onload = () => {
            const value = typeof reader.result === 'string' ? reader.result : '';
            resolve(value.length <= VIDEO_FRAME_MAX_CHARS && VIDEO_FRAME_RE.test(value) ? value : null);
          };
          reader.onerror = () => resolve(null);
          reader.readAsDataURL(blob);
        });
      })
      .catch(() => null)
      .finally(() => window.clearTimeout(timer));
  }

  function reconcileVideoStory(videos) {
    const list = (Array.isArray(videos) ? videos : []).filter((v) => {
      if (!v || v.status !== 'ok') return false;
      if (!VIDEO_STORY_ID_RE.test(String(v.story_id || '').toLowerCase())) return false;
      const scene = Number(v.scene_number);
      return Number.isInteger(scene) && scene >= 1 && scene <= 999;
    });
    if (!list.length) return null;
    const local = state.videoStory;
    if (!local) return list[0];
    const same = list
      .filter((v) => String(v.story_id).toLowerCase() === local.id)
      .sort((a, b) => Number(b.scene_number) - Number(a.scene_number))[0];
    if (same) {
      const scene = Number(same.scene_number);
      if (scene > local.sceneCount) return same;
      // Mesma cena, mas sem quadro salvo (ex.: falhou ao baixar): tenta buscá-lo de novo.
      if (scene === local.sceneCount && !local.frame) return same;
      return null;
    }
    // Nenhum vídeo da história local no servidor: adota a história mais recente se ela
    // foi concluída depois que a história local foi salva (ex.: cena terminou com a página fechada).
    const newest = list[0];
    const newestAt = Date.parse(newest.completed_at_iso || newest.created_at_iso || '') || 0;
    const localAt = Number(local.updatedAt) || 0;
    if (newestAt && newestAt > localAt) return newest;
    return null;
  }

  async function completeVideoStory(video) {
    if (!video || !video.id) return;
    const sub = state.videoSubmission && state.videoSubmission.videoId === video.id ? state.videoSubmission : null;
    if (sub) state.videoSubmission = null;
    const storyId = String((sub && sub.storyId) || video.story_id || '').toLowerCase();
    if (!VIDEO_STORY_ID_RE.test(storyId)) return;
    const existing = state.videoStory;
    const sceneNumber = Number((sub && sub.sceneNumber) || video.scene_number) || 0;
    if (!Number.isInteger(sceneNumber) || sceneNumber < 1 || sceneNumber > 999) return;
    if (existing && existing.id === storyId && existing.sceneCount > sceneNumber) return;
    const title = String((sub && sub.title) || video.story_title || videoStoryTitle(video.prompt || ''))
      .replace(/\s+/g, ' ').trim().slice(0, 80);
    const next = {
      id: storyId,
      title: title || 'Minha história',
      sceneCount: sceneNumber,
      lastPrompt: String(video.prompt || '').replace(/\s+/g, ' ').trim().slice(0, 1000),
      frame: null,
      updatedAt: Date.now(),
    };
    state.videoStory = next;
    state.videoStoryMode = 'continue';
    state.videoStorySaved = persistVideoStory();
    renderVideoStory();
    if (!video.frame_url) return;
    const frame = await fetchVideoFrame(video.frame_url);
    if (!frame) return;
    const current = state.videoStory;
    if (!current || current.id !== next.id || current.sceneCount !== next.sceneCount) return;
    current.frame = frame;
    state.videoStorySaved = persistVideoStory();
    renderVideoStory();
  }

  function finishVideoSuccess(video, token) {
    if (token !== state.videoPollToken) return;
    stopVideoPolling();
    stopVideoProcessingUI();
    state.generatingVideo = false;
    clearVideoAlert();
    // Um vídeo gerado com a chave do servidor prova que a cota grátis do servidor voltou.
    if (!state.clodKey) setServerExhausted(false);
    renderVideoResult(video);
    renderVideoStory();
    if (video.story_id) completeVideoStory(video).catch(() => {});
    loadStatus().catch(() => {});
    toast('Vídeo pronto!', 'ok');
    if (state.view === 'videos') {
      const result = $('#videoResult');
      if (result && result.scrollIntoView) {
        try { result.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); } catch (_) { /* ignorar */ }
      }
    }
  }

  function finishVideoFailure(video, token) {
    if (token !== state.videoPollToken) return;
    stopVideoPolling();
    stopVideoProcessingUI();
    state.generatingVideo = false;
    state.videoSubmission = null;
    const err = (video && video.error) || {};
    videoAlert(err.message || 'Não foi possível gerar o vídeo. Tente novamente.', 'err');
    if (err.code === 'auth' && state.clodKey) {
      // A chave da conta CLōD foi recusada: abre o formulário para conectar outra,
      // sem apagar a chave atual (o usuário decide quando desconectar ou trocar).
      state.clodOpen = true;
      setClodNotice(
        err.message || 'A chave da sua conta CLōD foi recusada. Copie outra chave em app.clod.io/user/api-keys e conecte novamente.',
        'err'
      );
      renderClodBox();
    }
    if (err.code === 'free_exhausted') {
      if (state.clodKey) {
        // O CLōD informou que a cota grátis do dia da conta conectada acabou (por exemplo, a
        // mesma conta CLōD usada pelo servidor, outra chave da mesma conta, ou vídeos já gastos
        // no site do CLōD): a marca vale para o dia UTC atual e some sozinha na meia-noite UTC
        // ou ao conectar outra chave. Outros erros de cota (orçamento, saldo) não marcam o dia.
        setClodExhausted(true);
        setClodNotice(
          err.message || 'Os vídeos grátis de hoje da sua conta CLōD já foram usados (são 3 vídeos grátis por dia por usuário CLōD; gerar outra chave na mesma conta não renova a cota). O limite é renovado à meia-noite (UTC). Para gerar agora, use outra conta CLōD (outro e-mail/login) ou adicione créditos em app.clod.io.',
          'warn'
        );
        renderVideoEngine();
      } else {
        // O CLōD recusou a cota grátis do dia da conta do servidor. Guarda o dia no navegador
        // para o painel não voltar a mostrar "3 de 3 restante(s)" quando o SQLite do Render for
        // reiniciado (deploy/spin-down) e o contador local zerar.
        setServerExhausted(true);
        renderVideoEngine();
      }
    }
    renderVideoGallery();
    renderVideoStory();
    loadStatus().catch(() => {});
  }

  function finishVideoError(message, token) {
    if (token !== state.videoPollToken) return;
    stopVideoPolling();
    stopVideoProcessingUI();
    state.generatingVideo = false;
    state.videoSubmission = null;
    videoAlert(message, 'err');
    renderVideoGallery();
    renderVideoStory();
    loadStatus().catch(() => {});
  }

  async function pollVideoOnce(id, token) {
    if (token !== state.videoPollToken) return;
    if (Date.now() - state.videoPollStartedAt > VIDEO_POLL_MAX_MS) {
      finishVideoError('A geração do vídeo demorou mais que o esperado. O vídeo pode aparecer na galeria em instantes — atualize a página para conferir.', token);
      return;
    }
    let video = null;
    try {
      const data = await api('/api/videos/' + encodeURIComponent(id), { timeout: 15000 });
      if (token !== state.videoPollToken) return;
      state.videoPollFailures = 0;
      video = data && data.video;
      if (!video) throw new Error('O servidor não retornou o estado do vídeo.');
    } catch (err) {
      if (token !== state.videoPollToken) return;
      if (err && err.status === 401) return;
      if (err && err.status === 404) {
        finishVideoError('O vídeo não foi encontrado no servidor. Ele pode ter sido removido ou o servidor foi reiniciado. Tente gerar novamente.', token);
        return;
      }
      state.videoPollFailures += 1;
      if (state.videoPollFailures >= VIDEO_POLL_MAX_FAILURES) {
        finishVideoError('Não foi possível acompanhar a geração agora (' + friendlyError(err) + '). O vídeo pode aparecer na galeria em instantes — atualize a página para conferir.', token);
        return;
      }
      scheduleVideoPoll(id, token, Math.min(10000, VIDEO_POLL_MS * state.videoPollFailures));
      return;
    }
    mergeVideo(video);
    if (video.status === 'ok') {
      finishVideoSuccess(video, token);
      return;
    }
    if (video.status === 'failed') {
      finishVideoFailure(video, token);
      return;
    }
    updateVideoProcessingProgress(video);
    scheduleVideoPoll(id, token, VIDEO_POLL_MS);
  }

  async function loadVideos() {
    const data = await api('/api/videos', { timeout: 20000 });
    state.videos = Array.isArray(data.videos) ? data.videos : [];
    renderVideoGallery();
    const active = state.videos.find((v) => v.status === 'queued' || v.status === 'processing');
    if (active) {
      startVideoPolling(active);
    } else if (state.activeVideoId) {
      stopVideoPolling();
      stopVideoProcessingUI();
      state.generatingVideo = false;
      state.videoSubmission = null;
      renderVideoStory();
    }
    // Se uma cena terminou com a página fechada/recarregada, sincroniza a história local
    // com o vídeo concluído mais recente do servidor (metadados e último quadro).
    const pendingStory = reconcileVideoStory(state.videos);
    if (pendingStory) completeVideoStory(pendingStory).catch(() => {});
  }

  async function submitVideo(evt) {
    evt.preventDefault();
    if (state.generatingVideo) return;
    const input = $('#videoPrompt');
    if (!input) return;
    const prompt = input.value.trim();
    const lim = limits();
    clearVideoAlert();
    if (prompt.length < 3) {
      videoAlert('Descreva o vídeo com pelo menos 3 caracteres.');
      input.focus();
      return;
    }
    if (prompt.length > lim.max_video_prompt_chars) {
      videoAlert('A descrição do vídeo excede o limite de ' + formatNumber(lim.max_video_prompt_chars) + ' caracteres.');
      input.focus();
      return;
    }
    const v = state.status && state.status.video ? state.status.video : null;
    const ownMode = !!state.clodKey;
    if (ownMode) {
      // Com a conta CLōD conectada, a cota válida é a da conta do usuário (3/dia),
      // independente da cota compartilhada do servidor.
      if (v && v.own_key_supported === false) {
        videoAlert('A geração de vídeos com a sua conta CLōD não está disponível neste servidor agora.', 'warn');
        return;
      }
      if (clodExhaustedToday()) {
        videoAlert('A cota grátis de hoje da sua conta CLōD já foi usada (são 3 vídeos grátis por dia por usuário CLōD, renovados à meia-noite UTC; gerar outra chave na mesma conta não renova a cota). Para gerar agora, use outra conta CLōD (outro e-mail/login), adicione créditos em app.clod.io e toque em “Trocar chave” para reconectar, ou aguarde a renovação.', 'warn');
        return;
      }
      // O contador local é por chave: não bloqueia aqui. O backend devolve a mensagem exata
      // se esta chave já usou os 3 vídeos de hoje ou se o CLōD recusar a cota da conta.
    } else {
      if (v && v.enabled === false) {
        videoAlert('A geração de vídeos não está disponível neste servidor agora.', 'warn');
        return;
      }
      const ownHint = (!v || v.own_key_supported !== false)
        ? ' Para ter 3 vídeos grátis por dia só para você, conecte sua conta CLōD gratuita no formulário acima.'
        : '';
      if (v && (serverExhaustedToday() || (Number(v.remaining_global) || 0) <= 0)) {
        videoAlert('A cota gratuita de vídeos de hoje do servidor já foi usada (o limite é compartilhado entre os usuários). O limite é renovado à meia-noite (UTC).' + ownHint, 'warn');
        return;
      }
      if (v && (Number(v.remaining_user) || 0) <= 0) {
        videoAlert('Você atingiu o limite diário de ' + formatNumber(v.daily_per_user) + ' vídeos grátis. O limite é renovado à meia-noite (UTC).' + ownHint, 'warn');
        return;
      }
    }
    const story = state.videoStory;
    const continueStory = !!(story && state.videoStoryMode === 'continue');
    let storyPayload = null;
    let submission = null;
    if (continueStory) {
      const nextScene = story.sceneCount + 1;
      if (nextScene > 999) {
        videoAlert('Esta história atingiu o limite de 999 cenas. Escolha “Começar do zero” para iniciar uma nova história.', 'warn');
        return;
      }
      storyPayload = { id: story.id, title: story.title, scene_number: nextScene };
      if (story.lastPrompt) storyPayload.previous_scene = story.lastPrompt;
      if (story.frame) storyPayload.start_frame = story.frame;
      submission = { mode: 'continue', storyId: story.id, title: story.title, sceneNumber: nextScene, videoId: null };
    } else {
      // "Começar do zero" (ou primeira história): só substitui a história atual quando o vídeo ficar pronto.
      const newId = newVideoStoryId();
      const title = videoStoryTitle(prompt) || 'Minha história';
      storyPayload = { id: newId, title, scene_number: 1 };
      submission = { mode: 'new', storyId: newId, title, sceneNumber: 1, videoId: null };
    }
    state.generatingVideo = true;
    renderVideoStory();
    showVideoProcessing({ status: 'queued', progress: 0 });
    try {
      // A chave da conta CLōD (quando conectada) vai só neste cabeçalho, apenas nesta
      // requisição; o servidor não a grava em banco nem em logs.
      const requestHeaders = ownMode ? { 'X-Clod-Key': state.clodKey } : null;
      const data = await api('/api/videos', {
        method: 'POST', body: { prompt, story: storyPayload }, timeout: 30000, headers: requestHeaders,
      });
      const video = data && data.video;
      if (!video) throw new Error('O servidor não retornou o vídeo criado.');
      submission.videoId = video.id;
      state.videoSubmission = submission;
      mergeVideo(video);
      startVideoPolling(video);
      loadStatus().catch(() => {});
    } catch (err) {
      if (err && err.status === 401) {
        state.generatingVideo = false;
        state.videoSubmission = null;
        stopVideoProcessingUI();
        renderVideoStory();
        return;
      }
      state.generatingVideo = false;
      state.videoSubmission = null;
      stopVideoProcessingUI();
      let message = friendlyError(err);
      if (err && err.retryAfter) message += ' Estimativa de liberação: ' + formatDuration(err.retryAfter) + '.';
      videoAlert(message, 'err');
      if (err && err.code === 'invalid_clod_key') {
        state.clodOpen = true;
        setClodNotice('A chave da sua conta CLōD enviada é inválida. Copie a chave completa em app.clod.io/user/api-keys e conecte novamente.', 'err');
        renderClodBox();
      }
      if (err && err.code === 'free_exhausted' && !ownMode) {
        setServerExhausted(true);
        renderVideoEngine();
      }
      renderVideoStory();
      loadStatus().catch(() => {});
    }
  }

  function openVideo(id) {
    const video = state.videos.find((v) => v.id === id);
    if (!video || video.status !== 'ok') return;
    renderVideoResult(video);
    const result = $('#videoResult');
    if (result && result.scrollIntoView) {
      try { result.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); } catch (_) { /* ignorar */ }
    }
  }

  async function deleteVideo(id) {
    if (!id) return;
    if (!window.confirm('Excluir este vídeo? Essa ação não pode ser desfeita.')) return;
    try {
      await api('/api/videos/' + encodeURIComponent(id), { method: 'DELETE', timeout: 15000 });
      state.videos = state.videos.filter((v) => v.id !== id);
      if (state.lastVideo && state.lastVideo.id === id) {
        state.lastVideo = null;
        resetVideoPlayer();
        const result = $('#videoResult');
        if (result) result.hidden = true;
      }
      renderVideoGallery();
      toast('Vídeo excluído.', 'ok');
    } catch (err) {
      if (!(err && err.status === 401)) toast(friendlyError(err), 'err');
    }
  }

  // ================================================================== SUPORTE
  function supportAlert(message, type = 'err', link = null) {
    const box = $('#supportAlert');
    if (!box) return;
    clearNode(box);
    box.className = 'support-alert' + (type === 'ok' ? ' is-ok' : type === 'warn' ? ' is-warn' : '');
    box.appendChild(icon(type === 'ok' ? 'check' : 'alert'));
    const body = make('div', 'support-alert-body');
    body.appendChild(make('span', '', message));
    if (link && link.href) {
      body.appendChild(document.createTextNode(' '));
      const a = make('a', 'support-alert-link', link.label || 'Abrir link');
      a.href = link.href;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      body.appendChild(a);
    }
    box.appendChild(body);
    box.hidden = false;
  }

  async function submitSupport(evt) {
    evt.preventDefault();
    const subjectEl = $('#supportSubject');
    const emailEl = $('#supportEmail');
    const messageEl = $('#supportMessage');
    const btn = $('#supportSubmit');
    const label = $('#supportSubmitLabel');
    const alertBox = $('#supportAlert');
    if (!subjectEl || !emailEl || !messageEl) return;
    const subject = subjectEl.value.trim().replace(/\s+/g, ' ');
    const email = emailEl.value.trim();
    const message = messageEl.value.trim();
    if (alertBox) alertBox.hidden = true;
    if (subject.length < 3) { supportAlert('Informe um assunto com pelo menos 3 caracteres.'); subjectEl.focus(); return; }
    if (message.length < 10) { supportAlert('Descreva o problema com pelo menos 10 caracteres.'); messageEl.focus(); return; }
    if (message.length > 4000) { supportAlert('A descrição excede o limite de 4000 caracteres.'); messageEl.focus(); return; }
    if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      supportAlert('Informe um e-mail válido ou deixe o campo vazio.'); emailEl.focus(); return;
    }
    setButtonLoading(btn, label, true, 'Enviando…');
    try {
      const res = await api('/api/support', { method: 'POST', body: { subject, message, email: email || null }, timeout: 45000 });
      const type = res.email_sent ? 'ok' : 'warn';
      const supportLink = res.email_sent ? null : { href: SUPPORT_ISSUES_URL, label: 'Abrir uma issue no GitHub' };
      supportAlert(res.message || 'Mensagem registrada.', type, supportLink);
      subjectEl.value = '';
      emailEl.value = '';
      messageEl.value = '';
      loadStatus().catch(() => {});
    } catch (err) {
      if (!(err && err.status === 401)) supportAlert(friendlyError(err));
    } finally {
      setButtonLoading(btn, label, false);
    }
  }

  // ================================================================== NAVEGAÇÃO / LAYOUT
  function switchView(view, persist = true) {
    if (!VIEW_META[view]) return;
    state.view = view;
    $$('.nav-item').forEach((btn) => btn.classList.toggle('is-active', btn.dataset.view === view));
    ['chat', 'images', 'videos', 'support'].forEach((name) => {
      const section = $('#view-' + name);
      if (section) section.hidden = name !== view;
    });
    const meta = VIEW_META[view];
    const eyebrow = $('#viewEyebrow');
    const title = $('#viewTitle');
    if (eyebrow) eyebrow.textContent = meta.eyebrow;
    if (title) title.textContent = meta.title;
    if (persist) store.set(STORE.view, view);
    closeSidebar();
    if (view === 'images') {
      updateImageCounter();
      renderServiceUI();
    }
    if (view === 'videos') {
      updateVideoCounter();
      renderServiceUI();
      renderVideoGallery();
      renderVideoStory();
    }
    if (view === 'support') renderEmailNote();
    if (view === 'chat') {
      const input = $('#chatInput');
      if (input && window.matchMedia('(min-width: 981px)').matches) input.focus();
    }
  }

  function openSidebar() {
    const sidebar = $('#sidebar');
    const scrim = $('#sidebarScrim');
    const btn = $('#menuBtn');
    if (!sidebar) return;
    sidebar.classList.add('is-open');
    if (scrim) scrim.hidden = false;
    if (btn) btn.setAttribute('aria-expanded', 'true');
  }

  function closeSidebar() {
    const sidebar = $('#sidebar');
    const scrim = $('#sidebarScrim');
    const btn = $('#menuBtn');
    if (!sidebar) return;
    sidebar.classList.remove('is-open');
    if (scrim) scrim.hidden = true;
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }

  async function handleCopyMessage(id) {
    const msg = state.messages.find((m) => String(m.id) === String(id));
    if (!msg) return;
    const ok = await copyText(msg.content || '');
    toast(ok ? 'Mensagem copiada para a área de transferência.' : 'Não foi possível copiar. Selecione o texto manualmente.', ok ? 'ok' : 'err', 2400);
  }

  function handleSpeakMessage(id) {
    const msg = state.messages.find((m) => String(m.id) === String(id));
    if (!msg) return;
    speakMessage(msg.id, msg.content || '');
  }

  function bindEvents() {
    const gateForm = $('#gateForm');
    if (gateForm) gateForm.addEventListener('submit', submitGate);

    const chatForm = $('#chatForm');
    if (chatForm) chatForm.addEventListener('submit', onChatSubmit);
    const chatInput = $('#chatInput');
    if (chatInput) {
      chatInput.addEventListener('input', () => { autoGrow(); updateCharCount(); });
      chatInput.addEventListener('keydown', (evt) => {
        if (evt.key === 'Enter' && !evt.shiftKey && !evt.isComposing) {
          evt.preventDefault();
          if (state.sending) return;
          chatForm.requestSubmit ? chatForm.requestSubmit() : chatForm.dispatchEvent(new Event('submit', { cancelable: true }));
        }
      });
    }
    if (chatInput) {
      chatInput.addEventListener('paste', (evt) => {
        const items = (evt.clipboardData && evt.clipboardData.items) || [];
        for (const item of items) {
          if (item.kind === 'file' && String(item.type || '').toLowerCase().startsWith('image/')) {
            const file = item.getAsFile();
            if (file) { evt.preventDefault(); handleImageFile(file); }
            break;
          }
        }
      });
    }
    const attachBtn = $('#attachBtn');
    const imageFile = $('#imageFile');
    if (attachBtn && imageFile) {
      attachBtn.addEventListener('click', () => {
        if (state.sending || state.uploading) return;
        imageFile.click();
      });
    }
    if (imageFile) {
      imageFile.addEventListener('change', () => {
        const file = imageFile.files && imageFile.files[0];
        imageFile.value = '';
        if (file) handleImageFile(file);
      });
    }
    const attachRemove = $('#attachRemove');
    if (attachRemove) {
      attachRemove.addEventListener('click', () => {
        if (state.uploading) return;
        clearUpload();
        const input = $('#chatInput');
        if (input) input.focus();
      });
    }
    const micBtn = $('#micBtn');
    if (micBtn) micBtn.addEventListener('click', toggleListening);
    const stopSpeakBtn = $('#stopSpeakBtn');
    if (stopSpeakBtn) stopSpeakBtn.addEventListener('click', stopSpeaking);

    const chips = $('#suggestionChips');
    if (chips) {
      chips.addEventListener('click', (evt) => {
        const chip = evt.target.closest('.chip');
        if (!chip) return;
        const prompt = chip.dataset.prompt || chip.textContent || '';
        if (state.sending) { toast('Aguarde a resposta atual terminar.', 'err', 2400); return; }
        sendMessage(prompt, { appendUser: true });
      });
    }

    const messagesBox = $('#messages');
    if (messagesBox) {
      messagesBox.addEventListener('click', (evt) => {
        const btn = evt.target.closest('[data-action]');
        if (!btn) return;
        const action = btn.dataset.action;
        const id = btn.dataset.msgId || (btn.closest('.msg') ? btn.closest('.msg').dataset.id : '');
        if (action === 'copy') handleCopyMessage(id);
        if (action === 'speak') handleSpeakMessage(id);
      });
    }

    const alerts = $('#chatAlerts');
    if (alerts) {
      alerts.addEventListener('click', (evt) => {
        const btn = evt.target.closest('[data-action]');
        if (!btn) return;
        if (btn.dataset.action === 'close-alert') clearChatAlerts();
        if (btn.dataset.action === 'retry-chat') {
          if (state.sending || !state.failedText) return;
          sendMessage(state.failedText, { appendUser: false });
        }
      });
    }

    const newChatBtn = $('#newChatBtn');
    if (newChatBtn) newChatBtn.addEventListener('click', () => newChat(true));

    $$('.nav-item').forEach((btn) => btn.addEventListener('click', () => switchView(btn.dataset.view)));

    const historyList = $('#historyList');
    if (historyList) {
      historyList.addEventListener('click', (evt) => {
        const btn = evt.target.closest('[data-action]');
        if (!btn) return;
        const id = btn.dataset.id;
        if (btn.dataset.action === 'open-conversation') openConversation(id);
        if (btn.dataset.action === 'delete-conversation') deleteConversation(id);
      });
    }

    const menuBtn = $('#menuBtn');
    if (menuBtn) menuBtn.addEventListener('click', openSidebar);
    const sidebarClose = $('#sidebarClose');
    if (sidebarClose) sidebarClose.addEventListener('click', closeSidebar);
    const sidebarScrim = $('#sidebarScrim');
    if (sidebarScrim) sidebarScrim.addEventListener('click', closeSidebar);

    const settingsBtn = $('#settingsBtn');
    if (settingsBtn) settingsBtn.addEventListener('click', openSettings);
    const settingsSide = $('#openSettingsSide');
    if (settingsSide) settingsSide.addEventListener('click', openSettings);
    const closeSettingsBtn = $('#closeSettingsBtn');
    if (closeSettingsBtn) closeSettingsBtn.addEventListener('click', closeSettings);
    const drawerScrim = $('#drawerScrim');
    if (drawerScrim) drawerScrim.addEventListener('click', closeSettings);

    const modelSelect = $('#modelSelect');
    if (modelSelect) modelSelect.addEventListener('change', onModelChange);

    const voiceSelect = $('#voiceSelect');
    if (voiceSelect) {
      voiceSelect.addEventListener('change', () => {
        state.voice.voiceURI = voiceSelect.value;
        store.set(STORE.voice, state.voice.voiceURI);
      });
    }
    const voiceRate = $('#voiceRate');
    const voiceRateValue = $('#voiceRateValue');
    if (voiceRate) {
      voiceRate.addEventListener('input', () => {
        const val = Math.min(1.6, Math.max(0.6, parseFloat(voiceRate.value) || 1));
        state.voice.rate = val;
        store.set(STORE.rate, String(val));
        if (voiceRateValue) voiceRateValue.textContent = val.toFixed(1).replace('.', ',') + 'x';
      });
      voiceRate.addEventListener('change', () => { if (state.voice.speaking) testVoice(); });
    }
    const autoRead = $('#autoReadToggle');
    if (autoRead) {
      autoRead.addEventListener('change', () => {
        state.voice.autoRead = autoRead.checked;
        store.set(STORE.autoRead, autoRead.checked ? '1' : '0');
        if (!state.voice.supported && autoRead.checked) {
          autoRead.checked = false;
          state.voice.autoRead = false;
          store.set(STORE.autoRead, '0');
          toast('Leitura em voz alta não é suportada neste navegador.', 'err');
        }
      });
    }
    const testVoiceBtn = $('#testVoiceBtn');
    if (testVoiceBtn) testVoiceBtn.addEventListener('click', testVoice);
    const stopVoiceBtn = $('#stopVoiceBtn');
    if (stopVoiceBtn) stopVoiceBtn.addEventListener('click', stopSpeaking);

    const logoutBtn = $('#logoutBtn');
    if (logoutBtn) logoutBtn.addEventListener('click', logout);

    const accountBtn = $('#accountBtn');
    if (accountBtn) {
      accountBtn.addEventListener('click', () => {
        if (state.auth.account && state.auth.account.email) { openSettings(); return; }
        if (state.auth.google_login) window.location.href = '/api/auth/google/start';
      });
    }

    const imageForm = $('#imageForm');
    if (imageForm) imageForm.addEventListener('submit', submitImage);
    const imagePrompt = $('#imagePrompt');
    if (imagePrompt) imagePrompt.addEventListener('input', updateImageCounter);
    const clearPromptBtn = $('#clearPromptBtn');
    if (clearPromptBtn) {
      clearPromptBtn.addEventListener('click', () => {
        if (state.generatingImage) return;
        if (imagePrompt) { imagePrompt.value = ''; updateImageCounter(); imagePrompt.focus(); }
        clearImageAlert();
      });
    }
    const reusePromptBtn = $('#reusePromptBtn');
    if (reusePromptBtn) {
      reusePromptBtn.addEventListener('click', () => {
        if (!state.lastImage || !imagePrompt) return;
        imagePrompt.value = state.lastImage.prompt || '';
        updateImageCounter();
        imagePrompt.focus();
        try { imageForm.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (_) { /* ignorar */ }
      });
    }
    const gallery = $('#imageGallery');
    if (gallery) {
      gallery.addEventListener('click', (evt) => {
        const btn = evt.target.closest('[data-action="delete-image"]');
        if (btn) deleteImage(btn.dataset.id);
      });
    }

    const videoForm = $('#videoForm');
    if (videoForm) videoForm.addEventListener('submit', submitVideo);
    const videoPrompt = $('#videoPrompt');
    if (videoPrompt) videoPrompt.addEventListener('input', updateVideoCounter);
    const videoClearBtn = $('#videoClearBtn');
    if (videoClearBtn) {
      videoClearBtn.addEventListener('click', () => {
        if (state.generatingVideo) return;
        if (videoPrompt) { videoPrompt.value = ''; updateVideoCounter(); videoPrompt.focus(); }
        clearVideoAlert();
      });
    }
    const videoReuseBtn = $('#videoReuseBtn');
    if (videoReuseBtn) {
      videoReuseBtn.addEventListener('click', () => {
        if (!state.lastVideo || !videoPrompt) return;
        videoPrompt.value = state.lastVideo.prompt || '';
        updateVideoCounter();
        videoPrompt.focus();
        if (videoForm) {
          try { videoForm.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (_) { /* ignorar */ }
        }
      });
    }
    const videoGallery = $('#videoGallery');
    if (videoGallery) {
      videoGallery.addEventListener('click', (evt) => {
        const btn = evt.target.closest('[data-action]');
        if (!btn) return;
        if (btn.dataset.action === 'delete-video') deleteVideo(btn.dataset.id);
        if (btn.dataset.action === 'open-video') openVideo(btn.dataset.id);
      });
    }
    const videoStoryContinueBtn = $('#videoStoryContinueBtn');
    if (videoStoryContinueBtn) videoStoryContinueBtn.addEventListener('click', () => setVideoStoryMode('continue'));
    const videoStoryNewBtn = $('#videoStoryNewBtn');
    if (videoStoryNewBtn) videoStoryNewBtn.addEventListener('click', () => setVideoStoryMode('new'));
    const clodConnectBtn = $('#clodConnectBtn');
    if (clodConnectBtn) clodConnectBtn.addEventListener('click', submitClodKey);
    const clodKeyInput = $('#clodKeyInput');
    if (clodKeyInput) {
      // Enter no campo da chave conecta a conta (não envia o formulário de vídeo).
      clodKeyInput.addEventListener('keydown', (evt) => {
        if (evt.key === 'Enter' && !evt.isComposing) {
          evt.preventDefault();
          submitClodKey();
        }
      });
    }
    const clodChangeBtn = $('#clodChangeBtn');
    if (clodChangeBtn) clodChangeBtn.addEventListener('click', startClodChange);
    const clodDisconnectBtn = $('#clodDisconnectBtn');
    if (clodDisconnectBtn) clodDisconnectBtn.addEventListener('click', disconnectClod);
    const clodCancelBtn = $('#clodCancelBtn');
    if (clodCancelBtn) clodCancelBtn.addEventListener('click', cancelClodChange);

    const supportForm = $('#supportForm');
    if (supportForm) supportForm.addEventListener('submit', submitSupport);

    document.addEventListener('keydown', (evt) => {
      if (evt.key !== 'Escape') return;
      const drawer = $('#settingsDrawer');
      if (drawer && drawer.classList.contains('is-open')) closeSettings();
      else closeSidebar();
    });

    window.addEventListener('beforeunload', () => {
      try { if (state.voice.synth) state.voice.synth.cancel(); } catch (_) { /* ignorar */ }
      try { if (state.stt.recognition) state.stt.recognition.abort(); } catch (_) { /* ignorar */ }
    });
  }

  // ================================================================== INICIALIZAÇÃO
  async function init() {
    initVoice();
    bindEvents();
    updateCharCount();
    autoGrow();
    updateImageCounter();
    updateVideoCounter();
    try {
      const auth = await api('/api/auth/status', { timeout: 15000 });
      state.auth = authFromPayload(auth);
      const authError = takeAuthErrorFromUrl();
      if (auth.required && !auth.authenticated) {
        if (auth.google_login_required && !auth.google_login) {
          showGate({
            locked: true,
            title: 'Login com Google indisponível',
            text: auth.message || 'O login com Google ainda não está configurado neste servidor.',
          });
          return;
        }
        showGate({ message: authError ? (AUTH_ERROR_MESSAGES[authError] || AUTH_ERROR_MESSAGES.google_error) : '' });
        return;
      }
      if (!auth.authenticated) {
        showGate({
          locked: true,
          title: 'Acesso público ainda não liberado',
          text: auth.message || 'O proprietário precisa definir JARVIS_ACCESS_CODE ou JARVIS_OPEN_ACCESS=true no servidor para liberar o acesso externo.',
        });
        return;
      }
      if (authError) {
        toast(AUTH_ERROR_MESSAGES[authError] || AUTH_ERROR_MESSAGES.google_error, 'err', 5000);
      }
      await enterApp(true);
    } catch (err) {
      showGate({
        locked: true,
        title: 'Servidor indisponível',
        text: friendlyError(err) + ' Verifique se o servidor do JARVIS AI está em execução e recarregue a página.',
      });
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
