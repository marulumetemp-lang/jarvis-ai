<a href="https://jarvis-ai-q8vm.onrender.com">
  <img src="docs/screenshots/00-banner.png" alt="JARVIS AI — Criado por Daniel | Assistente de IA open source com visão real" width="100%">
</a>

# JARVIS AI — Criado por Daniel

**Assistente de IA completo, open source e pronto para usar:** chat em Markdown, **análise de imagens por visão real**, geração real de imagens, voz no navegador, histórico de conversas, suporte com e-mail e deploy gratuito no Render.

<p>
  <a href="https://jarvis-ai-q8vm.onrender.com"><img src="https://img.shields.io/badge/Demo%20ao%20vivo-jarvis--ai--q8vm.onrender.com-ff2020?style=for-the-badge&logo=render&logoColor=white" alt="Demo ao vivo no Render"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/Licen%C3%A7a-MIT-22c55e?style=for-the-badge" alt="Licença MIT"></a>
  <a href="https://github.com/marulumetemp-lang/jarvis-ai/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/marulumetemp-lang/jarvis-ai/ci.yml?branch=main&style=for-the-badge&label=CI" alt="Status do CI"></a>
  <a href="CONTRIBUTING.md"><img src="https://img.shields.io/badge/PRs-bem--vindos-ff2020?style=for-the-badge" alt="PRs bem-vindos"></a>
</p>

<p>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/FastAPI-0.170-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Google%20Gemini-multimodal-4285F4?style=flat-square&logo=google&logoColor=white" alt="Google Gemini">
  <img src="https://img.shields.io/badge/SQLite-local-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/Frontend-HTML%20%2B%20CSS%20%2B%20JS-F7DF1E?style=flat-square&logo=javascript&logoColor=black" alt="HTML, CSS e JavaScript puros">
  <img src="https://img.shields.io/badge/Docker-pronto-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker">
  <img src="https://img.shields.io/badge/Testes-134%20passando-0A9EDC?style=flat-square&logo=pytest&logoColor=white" alt="134 testes passando">
  <img src="https://img.shields.io/badge/C%C3%B3digo%20de%20Conduta-Contributor%20Covenant%202.1-ff2020?style=flat-square" alt="Código de Conduta: Contributor Covenant 2.1">
</p>

**[▶ Abrir o demo ao vivo](https://jarvis-ai-q8vm.onrender.com)** · [Funcionalidades](#1-funcionalidades) · [Executar localmente](#4-instalação-e-execução-local) · [API](#13-resumo-da-api-somente-para-manutenção) · [Contribuir](CONTRIBUTING.md) · [English overview](#english-overview)

> [!NOTE]
> **Demo pública e gratuita:** entre com uma conta do Google (login gratuito via OAuth 2.0) para usar o site — sua conta é criada automaticamente no primeiro acesso. No plano gratuito do Render, a instância dorme após ~15 minutos sem acessos e o primeiro acesso depois disso pode levar de 30 a 60 segundos. Para uso contínuo, rode localmente ou faça seu próprio deploy.

## Por que o JARVIS AI se destaca

| | |
| --- | --- |
| **👁️ Visão real no chat** | Anexe uma imagem pelo clipe ou cole com `Ctrl+V` (PNG, JPG ou WEBP até 5 MB). O modelo multimodal descreve o conteúdo de verdade, e as **2 imagens mais recentes** continuam no contexto da conversa. |
| **🧠 Vários provedores, fallback de verdade** | Google Gemini pelo SDK oficial + OpenAI, Groq, OpenRouter, DeepSeek e endpoints compatíveis. Cada provedor é tentado uma vez, com cooldown e mensagem específica quando a cota acaba. |
| **🎨 Imagens geradas de verdade** | Geração real com validação dos bytes mágicos, galeria e download. Se o provedor principal falhar, cai automaticamente para o Pollinations gratuito — sem simulação. |
| **🎙️ Voz sem custo de API** | Ditado pelo microfone e leitura das respostas com a Web Speech API do navegador, com escolha de voz, velocidade e leitura automática opcional. |
| **🔐 Seguro e isolado por navegador** | Cookies assinados `HttpOnly`, conversas e uploads privados de cada navegador, limites por minuto/dia, CSP restritiva, validação de bytes e segredos somente no backend. |
| **🚀 Deploy gratuito em minutos** | `Dockerfile` + `render.yaml` com health check e plano free. Também roda localmente com Python e SQLite, sem banco externo e sem etapa de build no frontend. |

## Veja em ação

| Chat com análise real de imagem | Estúdio de geração de imagens |
| --- | --- |
| ![Chat do JARVIS analisando uma imagem com fundo vermelho e quadrado azul central](docs/screenshots/02-vision-analysis.png) | ![Estúdio de imagens gerando um farol ao pôr do sol](docs/screenshots/03-image-studio.png) |
| *A imagem de teste (fundo vermelho, quadrado azul) é descrita corretamente pelo Gemini com visão real.* | *Imagem real gerada via Pollinations após o fallback automático de provedores.* |

| Tela inicial (desktop) | Layout responsivo no celular |
| --- | --- |
| ![Tela inicial do JARVIS AI com o visual preto, vermelho e branco](docs/screenshots/01-welcome.png) | <img src="docs/screenshots/04-mobile.png" alt="Layout mobile do JARVIS AI" width="230"> |
| *Visual ELITE: preto, vermelho e branco, com fontes locais Syne, Manrope e JetBrains Mono.* | *A mesma experiência no celular, sem rolagem horizontal.* |

## Arquitetura em um relance

```mermaid
flowchart LR
  B["Navegador<br/>HTML + CSS + JS + Voz"] -->|"HTTPS / JSON"| A["FastAPI<br/>rotas, cookies, limites e CSP"]
  A --> S["Serviços<br/>chat · visão · uploads · imagens · suporte"]
  S --> R["Roteador de provedores<br/>prioridade · fallback · cooldown"]
  R --> G["Google Gemini<br/>chat, visão e imagens"]
  R --> O["OpenAI / Groq / OpenRouter<br/>DeepSeek / endpoint próprio"]
  R --> P["Pollinations<br/>imagens gratuitas"]
  A --> DB[("SQLite<br/>conversas, uso, tickets")]
  A --> F["data/<br/>uploads · generated"]
  A --> M["SMTP<br/>suporte por e-mail"]
```

**Stack:** Python 3.11+ · FastAPI · SQLite · `google-genai` · SDK OpenAI · HTML/CSS/JavaScript puros · Web Speech API · Docker · Render · pytest.

## Qualidade e testes

- **134 testes automatizados offline** (2 testes ao vivo opcionais, pulados por padrão) cobrindo acesso por código, login com Google (OAuth 2.0 / PKCE, sessão, logout e erros), cache de estáticos, upload/visão, privacidade, fallback, cotas, limites, imagens, vídeos (CLōD/LTX 2.5, cota diária, validação de MP4, erros), histórias em cenas (continuação com o último quadro, escolha continuar/do zero, quadro inicial no payload, extração real do quadro com ffmpeg, migração do banco), conta CLōD própria por usuário (validação da chave sem consumir cota, uso em submit/consulta/download, cota `video_own` separada da do servidor, funcionamento sem `CLOD_API_KEY`, recusa sem fallback, chave nunca persistida em banco/log/resposta, cota grátis do dia esgotada na resposta real `402 insufficient_quota` com devolução da vaga e sem degradar o servidor, mensagens específicas de permissão/orçamento da chave, reconhecimento de outras redações de cota grátis esgotada (`free video limit reached`, `daily free video…`, `out of free videos` etc.) sem confundir indisponibilidade/verificação humana/capacidade, mensagem de `insufficient_quota` com o detalhe original do CLōD (sem a chave), cota local por chave via impressão digital HMAC sem bloquear uma chave nova, código `free_exhausted` separado de erros de orçamento/saldo, devolução da reserva de vídeo interrompido no reinício e migração da coluna `scope`), PWA/app Android (manifest, ícones, Asset Links, página pública `/app`, download do APK com SHA-256, rotas públicas mesmo com login obrigatório) e suporte e roteamento.
- Nenhum teste comum acessa a internet ou gasta cota; os provedores são substituídos por fakes em `tests/conftest.py`.
- CI no GitHub Actions roda a suíte em Python 3.12 a cada push/PR.
- Verificação ao vivo no Render: análise real de imagem com `gemini-3.5-flash-lite` (cores e formas corretas), follow-up mantendo a imagem no contexto, isolamento entre navegadores (404 para terceiros) e geração real de imagem via fallback.

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## Para quem é

- Quem quer **um assistente de IA próprio**, com visão, voz, imagens e suporte, sem começar do zero.
- Quem estuda **aplicações full-stack de IA**: backend assíncrono, fallback entre provedores, segurança de uploads e deploy em contêiner.
- Quem quer **usar como base** para um produto ou projeto pessoal: a arquitetura é modular, o código é legível e a licença é MIT.

**Contribuições são muito bem-vindas!** Veja [CONTRIBUTING.md](CONTRIBUTING.md), as ideias de primeiras contribuições e o [Código de Conduta](CODE_OF_CONDUCT.md); depois abra uma issue com sua proposta.

---

## 1. Funcionalidades

| Área | O que faz |
| --- | --- |
| Chat | Conversa com o JARVIS em Markdown (títulos, listas, código, tabelas, links), com indicador de digitação, aviso de demora, botão de copiar, "Ouvir" em cada resposta e nova tentativa em caso de erro. |
| Análise de imagens | Anexe uma imagem (PNG, JPG ou WEBP, até 5 MB) pelo clipe no chat ou cole com Ctrl+V. A imagem vai ao modelo com visão (Gemini ou provedor compatível) e a resposta analisa o conteúdo de verdade. Sem texto, o JARVIS descreve a imagem. Imagens privadas por navegador, removidas após 3 dias. |
| Histórico | Conversas salvas por navegador (cookie assinado `jarvis_client`), com abrir, renomear (API) e excluir. |
| Voz | Ditado por microfone (o texto vai para o campo e você revisa antes de enviar), leitura das respostas em voz alta, escolha de voz, velocidade de 0,6x a 1,6x, parar a qualquer momento e leitura automática opcional. |
| Imagens | Geração real por provedor de imagem (Gemini/OpenAI-compatível) com fallback automático para o Pollinations gratuito; galeria, visualização, download e exclusão. Sem simulação: se nenhum provedor conseguir gerar, a interface mostra o erro específico. |
| Vídeos | **Aba temporariamente indisponível:** ao abrir a seção **Vídeos**, o site mostra o aviso “Esta aba não está disponível no momento. Quando estiver disponível, o Daniel irá avisar vocês.” e oculta o estúdio de vídeo (o HTML e a lógica continuam prontos para reativar removendo o `hidden` de `#videoStudio` e o aviso `#videoUnavailable`). Quando ativa, a seção oferece geração real de vídeos curtos de **5 segundos com áudio** pelo modelo gratuito **LTX 2.5** do serviço **CLōD**: até **3 vídeos grátis por dia em todo o servidor** (cota controlada no backend e renovada à meia-noite UTC), acompanhamento do andamento na tela, player, galeria, download e exclusão. Se a geração falhar, a vaga do dia é devolvida. **Conta CLōD própria (opcional):** cada pessoa pode conectar a própria conta gratuita do CLōD (entre no CLōD, gere uma chave de API e cole no JARVIS) para ter **3 vídeos grátis por dia só para si**, sem consumir a cota do servidor; a chave fica salva somente no `localStorage` do navegador (separada por conta Google ou visitante), é validada sem gerar vídeo e só chega ao backend para validar e gerar os seus vídeos, sem ser gravada em banco nem em logs (o servidor guarda apenas uma impressão digital HMAC-SHA256 para contar a cota diária por chave; a cota grátis real é de 3 vídeos por dia por usuário CLōD, e gerar outra chave na mesma conta não renova a cota). **História em cenas:** cada vídeo vira uma cena; no dia seguinte (ou quando quiser) o usuário escolhe **Continuar história** — a próxima cena parte do último quadro e da descrição da cena anterior — ou **Começar do zero**. A história fica salva neste navegador. |
| Resiliência | Se o provedor principal falhar, o JARVIS tenta outro provedor configurado — cada um no máximo uma vez (com no máximo 1 nova tentativa em erro transitório). |
| Limites | Limites por minuto e por dia (por navegador e globais), limite de concorrência, tamanho de entrada/saída, histórico reduzido e proteção contra abuso. |
| Uso | Tokens **medidos** informados pelo provedor são somados; respostas sem metadados de uso são sinalizadas e não entram na soma de tokens. |
| Suporte | Perguntas frequentes + formulário que registra o ticket e tenta enviar por SMTP (Gmail). Só informa "enviada" depois que o servidor SMTP aceita a mensagem; sem SMTP, avisa que o e-mail não foi enviado e oferece abrir uma issue no GitHub. |
| Acesso | **Login com conta Google** (`JARVIS_REQUIRE_GOOGLE_LOGIN=true`): botão "Entrar com Google", conta criada automaticamente no primeiro acesso, sessão própria do JARVIS e chip da conta no topo. Também funcionam o acesso público (`JARVIS_OPEN_ACCESS=true`) e o código de acesso (`JARVIS_ACCESS_CODE`); sem nenhum deles, só aceita requisições diretas de `127.0.0.1`/`::1`. |

### Como o fallback de IA funciona

1. O JARVIS tenta primeiro o modelo selecionado (ou o provedor principal, em "Automático").
2. Se a falha for **cota (429), autenticação, modelo inexistente, timeout, 5xx ou erro inesperado**, tenta em ordem de prioridade os demais provedores configurados que suportam a tarefa (chat ou imagem).
3. Cada par provedor + modelo é tentado **uma única vez** por requisição; a única exceção é **uma** nova tentativa automática quando o erro é transitório (timeout, 5xx, falha de rede).
4. Erros de **política de conteúdo** e de **requisição inválida** encerram a tentativa sem fallback (o problema é da mensagem, não do provedor).
5. Provedor em espera (*cooldown*) é pulado nas próximas requisições até o prazo estimado, evitando alternância infinita e gasto desnecessário.
6. Se todos estiverem com cota esgotada, o chat responde exatamente:

   > Não foi possível responder porque os serviços de IA disponíveis atingiram seus limites de utilização. Aguarde a renovação da cota ou configure outro provedor.

   A geração de imagens tem mensagem própria, também específica para cota.

> **Imagens:** a cadeia padrão é `gemini → openai → … → pollinations` (somente provedores com modelo de imagem habilitado). O Pollinations é o último recurso porque é gratuito e sem chave; provedores pagos/com cota configurados antes dele têm preferência.

> **Importante:** as cotas são de cada provedor e de cada conta. O JARVIS nunca presume que dois provedores compartilham a mesma cota gratuita; o fallback só ajuda se o outro provedor estiver configurado **e** tiver cota disponível na conta dele.

---

## 2. Estrutura do projeto

```
jarvis-ai/
├── app/
│   ├── main.py              # FastAPI: rotas, acesso, uploads, middleware, cabeçalhos, estáticos
│   ├── config.py            # Configuração via .env (somente backend)
│   ├── android_app.py       # App Android (TWA): metadados, Asset Links, página /app e dados do APK
│   ├── db.py                # SQLite: conversas, mensagens, imagens, vídeos, uploads, uso, eventos, tickets
│   ├── security.py          # Sessão assinada, cookies, limite de taxa, validações
│   ├── schemas.py           # Validação dos corpos das requisições
│   ├── providers/
│   │   ├── base.py          # Contrato de provedor, erros padronizados, detecção de imagem
│   │   ├── gemini.py        # Google Gemini (SDK oficial google-genai)
│   │   ├── openai_compat.py # OpenAI, Groq, OpenRouter, DeepSeek e endpoint personalizado
│   │   ├── pollinations.py  # Imagens gratuitas sem chave (último recurso de imagem)
│   │   └── router.py        # Prioridade, fallback, retry único, cooldowns, catálogo de modelos
│   └── services/
│       ├── chat.py          # Regras do chat, histórico multimodal, cotas, mensagens de erro
│       ├── images.py        # Geração, validação de bytes, armazenamento e entrega
│       ├── clod_video.py    # Cliente HTTP do serviço de vídeo CLōD (enviar, acompanhar, baixar)
│       ├── videos.py        # Vídeos curtos: cota diária atômica, job assíncrono, MP4 e história em cenas
│       ├── uploads.py       # Upload de imagens para visão (validação e armazenamento)
│       └── email_service.py # Envio via SMTP
├── static/
│   ├── index.html           # Interface (SPA)
│   ├── app.html             # Página pública de download do app Android (/app)
│   ├── privacidade.html     # Política de privacidade (/privacidade)
│   ├── manifest.webmanifest # Manifest PWA/TWA do JARVIS
│   ├── css/style.css        # Estilo ELITE responsivo
│   ├── css/app.css          # Estilo da página de download do app
│   ├── js/app.js            # Lógica da interface
│   ├── js/app-page.js       # Copiar SHA-256 na página do app
│   ├── fonts/               # Fontes locais (Syne, Manrope, JetBrains Mono)
│   ├── img/                 # Favicon e ícones do app (192, 512, maskable, Apple)
│   └── download/            # APK assinado do app Android servido em /download/android
├── docs/
│   └── screenshots/         # Banner e capturas de tela usadas no README
├── .github/
│   ├── workflows/ci.yml     # CI: pytest em Python 3.12
│   ├── ISSUE_TEMPLATE/      # Modelos de bug e sugestão
│   └── pull_request_template.md
├── tests/                   # Testes automatizados (pytest, provedores falsos, sem rede)
├── data/                    # Criado em execução: jarvis.db + generated/ + videos/ + uploads/ (ignorado pelo git)
├── run.py                   # Inicialização do servidor (Uvicorn)
├── docker-entrypoint.py     # Ajusta o dono do volume persistente e reduz privilégios no contêiner
├── requirements.txt         # Dependências de execução
├── requirements-dev.txt     # Dependências + pytest
├── .env.example             # Modelo de configuração (sem segredos)
├── LICENSE                  # Licença MIT
├── CONTRIBUTING.md          # Como contribuir e rodar os testes
├── SECURITY.md              # Política de segurança
├── CODE_OF_CONDUCT.md       # Código de conduta (Contributor Covenant 2.1)
├── CHANGELOG.md             # Histórico de versões
├── .gitignore / .dockerignore
├── Dockerfile               # Imagem pronta para deploy
├── render.yaml              # Blueprint de deploy no Render (Docker, grátis por padrão)
└── pytest.ini
```

---

## 3. Requisitos

- Python **3.11 ou superior** (testado em Python 3.14 no Windows).
- Navegador moderno: Chrome, Edge ou Safari recentes (para voz, o ideal é Chrome/Edge; veja a seção 8).
- Opcional: Docker (para publicar como contêiner).

---

## 4. Instalação e execução local

Os comandos abaixo são para **PowerShell** (Windows). Em Linux/macOS, use os equivalentes de shell.

```powershell
cd "C:\Users\user\Documents\Default Project\jarvis-ai"

# 1) Ambiente virtual
python -m venv .venv
.\.venv\Scripts\Activate.ps1
# Se o PowerShell bloquear a ativação, rode antes:
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# 2) Dependências (para testar, use requirements-dev.txt, que já inclui as de execução)
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt

# 3) Configuração: copie o modelo e edite o .env
Copy-Item .env.example .env
notepad .env

# 4) Executar
python run.py
```

Abra **http://127.0.0.1:8000**. Com `JARVIS_OPEN_ACCESS=true` (padrão do `.env.example`), o site abre direto, sem senha. Se você preferir exigir um código, use `JARVIS_OPEN_ACCESS=false` e preencha `JARVIS_ACCESS_CODE`. Para exigir login com conta Google, defina `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI=http://localhost:8000/api/auth/google/callback` e `JARVIS_REQUIRE_GOOGLE_LOGIN=true` (veja a seção 5).

Em Linux/macOS:

```bash
cd jarvis-ai
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python run.py
```

O servidor escuta por padrão em `127.0.0.1:8000`. Para mudar localmente: `HOST`, `PORT` e `LOG_LEVEL` (veja `run.py`).

> **O arquivo `.env` é lido apenas pelo backend.** Ele está no `.gitignore` e não deve ser commitado nem enviado ao frontend. As chaves nunca aparecem no JavaScript, nas respostas da API ou nos logs de erro (mensagens de provedor passam por sanitização).

---

## 5. Configuração do `.env`

Copie `.env.example` para `.env`. As principais variáveis:

### Acesso e segurança

| Variável | Descrição |
| --- | --- |
| `OWNER_NAME` | Nome exibido como criador/dono (padrão `Daniel`). |
| `JARVIS_OPEN_ACCESS` | `true` (padrão do `.env.example`) libera o acesso público **sem código/senha** para qualquer pessoa. Tem prioridade sobre `JARVIS_ACCESS_CODE`. Use `false` se quiser exigir login. |
| `JARVIS_ACCESS_CODE` | Código opcional exigido na tela de login **somente quando `JARVIS_OPEN_ACCESS=false`**. Se ambos ficarem vazios/desligados, o app só aceita acesso direto local (`127.0.0.1`/`::1`) sem cabeçalhos de proxy. |
| `JARVIS_SECRET_KEY` | Chave usada para assinar os cookies de sessão (`jarvis_session`, `jarvis_client` e `jarvis_oauth_state`). Gere com `python -c "import secrets; print(secrets.token_hex(32))"`. Sem ela, o app usa uma chave temporária e as sessões caem ao reiniciar. |
| `JARVIS_DATA_DIR` | Pasta de dados (padrão `jarvis-ai/data`). Contém `jarvis.db`, `generated/`, `videos/` e `uploads/`. |
| `LOGIN_RATE_LIMIT_PER_10MIN` | Tentativas de login por IP a cada 10 minutos (padrão 10). Vale para o código de acesso e para o início do login com Google. |
| `GOOGLE_CLIENT_ID` | ID do cliente OAuth 2.0 (tipo **Aplicativo da Web**) criado no Google Cloud. Necessário para o login com Google. |
| `GOOGLE_CLIENT_SECRET` | Segredo do mesmo cliente OAuth 2.0. Fica somente no servidor; nunca vai ao frontend nem ao repositório. |
| `GOOGLE_REDIRECT_URI` | URL de retorno cadastrada no Google Cloud, ex.: `https://seu-site.onrender.com/api/auth/google/callback` ou `http://localhost:8000/api/auth/google/callback`. Se ficar vazio, é derivada do endereço da requisição. |
| `JARVIS_REQUIRE_GOOGLE_LOGIN` | `true` exige login com conta Google em todas as rotas `/api/*` (tem prioridade sobre `JARVIS_OPEN_ACCESS` e `JARVIS_ACCESS_CODE`). Com `false` (padrão), o botão "Entrar com Google" aparece como opção quando as credenciais estão configuradas, sem mudar o modo de acesso atual. |

**Como criar o login com Google (gratuito):** no [Google Cloud Console](https://console.cloud.google.com/), crie um projeto, configure a tela de consentimento (tipo Externo, escopos `openid`, `email` e `profile`) e crie uma credencial **ID do cliente OAuth → Aplicativo da Web** com as URIs de redirecionamento autorizadas (a de produção e, se quiser testar localmente, `http://localhost:8000/api/auth/google/callback`) e as origens JavaScript correspondentes. Publique o app como "Em produção" para permitir qualquer conta Google. O JARVIS guarda apenas identificador da conta, nome, e-mail e foto de perfil; veja a página `/privacidade`.

### Provedores de IA

| Variável | Descrição |
| --- | --- |
| `GEMINI_API_KEY` | Chave do Google AI Studio (também aceita `GOOGLE_API_KEY`). |
| `GEMINI_MODEL` | Modelo de chat Gemini (padrão `gemini-3.5-flash-lite`). |
| `GEMINI_IMAGE_MODEL` | Modelo de imagem Gemini (padrão `gemini-3.1-flash-image`). Deixe vazio para desativar o Gemini como gerador de imagens. |
| `OPENAI_API_KEY` | Chave da OpenAI (opcional). |
| `OPENAI_MODEL` / `OPENAI_IMAGE_MODEL` | Modelos da OpenAI (padrões `gpt-4o-mini` / `gpt-image-1`). |
| `OPENAI_BASE_URL` | Endpoint compatível com OpenAI (padrão `https://api.openai.com/v1`). |
| `GROQ_API_KEY` / `GROQ_MODEL` | Groq (compatível com OpenAI; sem geração de imagens por padrão). |
| `OPENROUTER_API_KEY` / `OPENROUTER_MODEL` | OpenRouter. |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_MODEL` | DeepSeek. |
| `CUSTOM_API_KEY`, `CUSTOM_BASE_URL`, `CUSTOM_MODEL`, `CUSTOM_NAME`, `CUSTOM_IMAGE_MODEL` | Qualquer endpoint compatível com OpenAI. `CUSTOM_BASE_URL` é obrigatório para ativar. |
| `POLLINATIONS_ENABLED` | `true` (padrão) ativa o Pollinations como gerador de imagem gratuito, sem chave. Use `false` para desativar (por exemplo, por privacidade ou se a rede bloquear o serviço). |
| `POLLINATIONS_IMAGE_MODEL` | Modelo do Pollinations (padrão `flux`). |
| `POLLINATIONS_BASE_URL` | Endpoint do Pollinations (padrão `https://image.pollinations.ai`). |
| `PROVIDER_ORDER` | Prioridade dos provedores (padrão `gemini,openai,groq,openrouter,deepseek,custom,pollinations`). O primeiro configurado disponível é o principal; o Pollinations só participa de imagens. |
| `IMAGE_SIZE` | Tamanho pedido aos provedores de imagem (padrão `1024x1024`; a camada gratuita do Pollinations entrega até 768x768). |

Cada provedor compatível com OpenAI aceita `*_IMAGE_MODEL` próprio (`OPENAI_IMAGE_MODEL`, `CUSTOM_IMAGE_MODEL`, etc.) para habilitá-lo também em imagens. Provedores sem modelo de imagem configurado continuam funcionando apenas para chat.

**Visão (análise de imagens):** o Gemini aceita imagens nativamente. Provedores compatíveis com OpenAI (OpenAI, OpenRouter, custom etc.) enviam a imagem como `image_url` com data URL quando `OPENAI_VISION=true` (padrão); defina `OPENAI_VISION=false` se o seu modelo compatível for somente texto. Ao analisar uma imagem, o JARVIS só usa provedores com visão (não cai para um provedor só-texto); se nenhum tiver visão, responde `503 vision_not_configured` com instrução clara.

**Modelos:** o seletor de modelos da interface é montado a partir de `GET /api/models`: ele lista os modelos disponíveis na conta de cada provedor configurado (com cache) e sempre inclui o modelo padrão de cada um. Se a listagem falhar, o app usa os modelos padrão do `.env` sem quebrar.

### Vídeos (CLōD · LTX 2.5)

| Variável | Descrição |
| --- | --- |
| `CLOD_API_KEY` | Chave de API da conta CLōD (`https://app.clod.io/user/api-keys`) usada como cota compartilhada do servidor (3 vídeos/dia no total). Fica somente no servidor. É opcional: sem ela, os vídeos continuam disponíveis para quem conectar a própria conta CLōD na seção **Vídeos** (desde que `CLOD_BASE_URL` e `CLOD_VIDEO_MODEL` estejam definidos); sem chave do servidor e sem conta conectada, a geração fica indisponível (o resto do site continua funcionando). |
| `CLOD_BASE_URL` | Endpoint da API CLōD (padrão `https://api.clod.io/v1`). |
| `CLOD_VIDEO_MODEL` | Modelo de vídeo (padrão `clod/ltx-2p5`, o modelo gratuito LTX 2.5 com 3 vídeos grátis por dia; os demais modelos de vídeo são pagos). |
| `CLOD_VIDEO_SECONDS` | Duração do clipe em segundos (padrão `5`, faixa 1–10; alterar para mais de 5 pode sair da cota gratuita). |
| `VIDEO_TIMEOUT_SECONDS` | Tempo máximo de espera pela geração (padrão `300`). |
| `VIDEO_POLL_INTERVAL_SECONDS` | Intervalo entre consultas ao serviço de vídeo (padrão `4`). |

A API CLōD é assíncrona: o JARVIS envia o trabalho, acompanha em segundo plano e baixa o MP4 autenticado (o link assinado do provedor expira em 24 h) para `data/videos/`, servindo-o pela própria API somente ao dono do vídeo. A chave do servidor nunca vai ao frontend nem aos logs. Para a **história em cenas**, o último quadro de cada vídeo é extraído como JPEG com o ffmpeg estático do pacote `imageio-ffmpeg` (dependência do `requirements.txt`) para `data/video_frames/` e servido em `GET /api/videos/{id}/frame`; ao continuar, o navegador reenvia esse quadro (data URI) em `story.start_frame` e o backend o repassa ao CLōD no campo `image` (image-to-video do LTX 2.5).

**Conta CLōD do próprio usuário (opcional):** o CLōD não oferece cadastro/ login programático para terceiros, então a conexão é manual: a pessoa entra ou cria a conta gratuita em `https://app.clod.io/auth` (pode usar a mesma conta do Google), gera uma chave de API com permissão de API (preset API ou Full; chaves somente leitura ou de faturamento não geram vídeos) em `https://app.clod.io/user/api-keys` e cola no painel **Sua conta CLōD** da seção **Vídeos**. O frontend guarda a chave somente no `localStorage` daquele navegador, escopada pelo e-mail da conta Google (ou `local` para visitante), e nunca a exibe de novo. Para conectar, o frontend chama `POST /api/videos/clod/validate` (JSON `{"api_key": ...}`, limite de 6 tentativas/minuto, sem consumir cota); o backend confere o formato (texto ASCII imprimível de 16 a 1024 caracteres), consulta `GET /v1/videos?limit=1` no CLōD e responde `400 clod_key_rejected` (chave inválida: 401 ou `invalid_api_key`), `400 clod_key_restricted` (a chave autentica mas está restrita — preset sem permissão de API, IP bloqueado, modelo não permitido, sandbox/orçamento esgotado, time ausente etc. — com a mensagem específica do motivo informado pelo CLōD), `400 invalid_clod_key`, `429 rate_limited` ou `503 clod_validation_unavailable` — nunca `401`, para não deslogar o usuário. Cota grátis do dia esgotada (402/429) não invalida a chave: ela conecta e a geração mostra a mensagem de cota. Ao gerar, o frontend envia a chave no cabeçalho `X-Clod-Key` de `POST /api/videos`; o backend usa a chave apenas em memória na tarefa daquele vídeo (envio, consultas e download) e **não a grava em banco, arquivos ou logs** (ela é redigida de qualquer detalhe de erro). Os vídeos com chave própria entram no tipo de cota `video_own` (3/dia por chave, **sem** cota global e sem consumir a cota do servidor); o limite local é contado por uma impressão digital HMAC-SHA256 da chave (`api_requests.scope`), então trocar de chave não herda o contador da chave anterior e a chave em si nunca é persistida; `/api/status` expõe `own_key_supported`, `own_today` e `own_remaining` (estes dois são só o uso agregado do navegador no dia, não um bloqueio por chave). Se o CLōD recusar a chave (401/403), o vídeo falha com código `auth` e mensagem específica, sem cair para a chave do servidor e sem marcar o serviço do servidor como degradado; a vaga é devolvida e o frontend abre o formulário para conectar outra chave. Códigos de permissão/orçamento da chave própria (`insufficient_scope`, `model_not_allowed`, `ip_not_allowed`, `budget_exceeded`, `apikey_budget_exceeded`, `project_budget_exceeded`, `free_allowance_unavailable`, `human_check_required`) têm mensagens específicas em português. **Cota grátis é por usuário CLōD (login):** são 3 vídeos grátis por dia por usuário CLōD (renovados à meia-noite UTC); conectar a mesma conta CLōD usada pelo servidor não gera cota extra, **gerar outra chave na mesma conta CLōD também não renova a cota** e entrar com o mesmo e-mail/Google continua sendo o mesmo usuário CLōD (para outra cota, use outra conta CLōD, com outro e-mail/login). Quando os vídeos grátis do dia acabam, a API real do CLōD responde `402 insufficient_quota` (por exemplo, com “Your free videos for today are used up (they reset at midnight UTC)”, “Free video limit reached” ou outra redação de cota grátis esgotada); o JARVIS reconhece essas respostas (além do `429 free_requests_exhausted` documentado) por códigos (`free_requests_exhausted`, `free_allowance_exhausted`, `free_quota_exhausted`) e por frases de cota grátis de vídeo esgotada, sem confundir `free_allowance_unavailable`, `human_check_required` nem `model_at_capacity` (“free capacity”), devolve a vaga e falha com `error.code="free_exhausted"` e a mensagem “Os vídeos grátis de hoje da sua conta CLōD já foram usados (são 3 vídeos grátis por dia por usuário CLōD; gerar outra chave na mesma conta não renova a cota). O limite é renovado à meia-noite (UTC). Para gerar agora, use outra conta CLōD (outro e-mail/login) ou adicione créditos em app.clod.io.” (sem chave própria, o código também é `free_exhausted` e a mensagem é “Os vídeos grátis de hoje já foram usados. O limite é renovado à meia-noite (UTC).”). Quando o CLōD responde `402 insufficient_quota` sem o texto de cota grátis (por exemplo, só “Insufficient balance for this video…”), o JARVIS não sabe se faltam créditos ou se a cota grátis do dia acabou: devolve `error.code="quota"` com uma mensagem que cobre os dois casos, orienta a usar outra conta CLōD (outro e-mail/login) ou adicionar créditos em `app.clod.io` e anexa o detalhe original do CLōD sanitizado (sem a chave) — o botão continua habilitado para tentar de novo após adicionar créditos ou trocar de conta. Quando o CLōD recusa a cota grátis do dia da conta do servidor, o backend marca o dia em memória (`/api/status` → `video.server_exhausted_today=true`, `remaining_user`/`remaining_global` = 0) e passa a responder `429 free_exhausted` sem reservar vaga nem chamar o CLōD de novo até a meia-noite UTC (a chave própria continua funcionando); o frontend guarda a mesma marca por conta no `localStorage` (`jarvis.serverVideoExhausted.v1:<conta>`) para o painel não voltar a mostrar “3 de 3 restante(s)” quando o SQLite efêmero do Render reiniciar (deploy/spin-down), limpa a marca ao gerar com sucesso com a chave do servidor e mostra “Cota grátis de hoje do servidor esgotada no CLōD” no lugar do contador. Erros de orçamento/saldo da chave (`budget_exceeded`, `apikey_budget_exceeded`, `project_budget_exceeded`, `insufficient_quota` sem menção a vídeos grátis — exibido com o detalhe original do CLōD e orientação para usar outra conta CLōD ou adicionar créditos em `app.clod.io` —, `free_allowance_unavailable`, `human_check_required`) continuam com `error.code="quota"` e **não** marcam a conta como esgotada. Só `free_exhausted` marca a conta conectada como esgotada até a meia-noite UTC (`localStorage` `jarvis.clodExhausted.v2:<conta>`, que expira sozinha no dia seguinte e é limpa ao conectar, trocar ou desconectar a chave); a marca antiga `jarvis.clodExhausted.v1:<conta>`, gravada pela versão anterior em qualquer erro de cota (inclusive sandbox/sem saldo), é ignorada e removida ao carregar a conexão; a interface então explica que a cota é do usuário CLōD e desabilita a geração até renovar. O frontend não bloqueia mais a geração pelo contador local `own_remaining`; se a chave já usou as 3 vagas do dia, o backend responde `429 daily_video_limit_user` com a explicação de que a cota é por usuário CLōD (login). A chave fica salva somente no navegador onde foi conectada (para usar em outro aparelho/navegador, conecte novamente lá). `GET /api/status` também informa `video.own_key_supported` (base URL + modelo definidos) mesmo quando `CLOD_API_KEY` não está configurada.

### Limites do aplicativo (contados no servidor)

Estes números **não são cotas dos provedores** — são limites do próprio JARVIS para evitar abuso e controlar custo.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `RATE_LIMIT_PER_MINUTE` | 12 | Mensagens de chat por minuto por navegador. |
| `IMAGE_RATE_LIMIT_PER_MINUTE` | 6 | Gerações de imagem por minuto por navegador. |
| `VIDEO_RATE_LIMIT_PER_MINUTE` | 2 | Gerações de vídeo por minuto por navegador. |
| `DAILY_REQUESTS_PER_USER` | 120 | Respostas de chat bem-sucedidas por dia (UTC) por navegador. |
| `DAILY_REQUESTS_GLOBAL` | 600 | Respostas de chat bem-sucedidas por dia (UTC) no servidor. |
| `DAILY_IMAGE_REQUESTS_PER_USER` | 15 | Imagens geradas por dia (UTC) por navegador. |
| `DAILY_IMAGE_REQUESTS_GLOBAL` | 60 | Imagens geradas por dia (UTC) no servidor. |
| `DAILY_VIDEO_REQUESTS_PER_USER` | 3 | Vídeos por dia (UTC) por usuário. Vale para a cota do servidor e, separadamente, para cada chave CLōD própria usada pelo usuário (`video_own`, contado por impressão digital HMAC da chave — trocar de chave começa um contador novo, e o CLōD continua limitando a conta a 3/dia mesmo com chaves diferentes). O padrão iguala a cota gratuita da conta CLōD. |
| `DAILY_VIDEO_REQUESTS_GLOBAL` | 3 | Vídeos por dia (UTC) em todo o servidor usando a chave `CLOD_API_KEY` (não se aplica aos vídeos com a conta CLōD do próprio usuário). **Não aumente** acima da cota gratuita da conta CLōD (3/dia): acima disso o serviço recusa por falta de saldo, sem cobrar. |
| `DAILY_SUPPORT_PER_HOUR` | 3 | Mensagens de suporte por hora (janela móvel) por navegador. Há também um limite fixo de 2 por minuto. |
| `MAX_CONCURRENCY` | 2 | Chamadas simultâneas aos provedores de IA. |
| `MAX_INFLIGHT_PER_CLIENT` | 2 | Solicitações simultâneas por navegador. |
| `MAX_OUTPUT_TOKENS` | 2048 | Limite de tokens de saída pedido ao modelo. |
| `MAX_INPUT_CHARS` | 6000 | Tamanho máximo de uma mensagem de chat. |
| `MAX_IMAGE_PROMPT_CHARS` | 800 | Tamanho máximo da descrição de imagem. |
| `MAX_VIDEO_PROMPT_CHARS` | 1000 | Tamanho máximo da descrição de vídeo. |
| `HISTORY_MAX_MESSAGES` / `HISTORY_MAX_CHARS` | 12 / 12000 | Histórico enviado ao modelo (mensagens mais recentes). |
| `MAX_UPLOAD_BYTES` | 5242880 (5 MB) | Tamanho máximo da imagem enviada para análise (PNG, JPG ou WEBP, validada pelos bytes reais). |
| `MAX_UPLOAD_STORAGE_BYTES` | 268435456 (256 MB) | Orçamento total em disco para imagens enviadas; ao passar disso, os uploads mais antigos são apagados. |
| `MAX_CONVERSATIONS_PER_USER` | 100 | Conversas mantidas por navegador (as mais antigas são removidas). |
| `CHAT_TIMEOUT_SECONDS` / `IMAGE_TIMEOUT_SECONDS` / `VIDEO_TIMEOUT_SECONDS` | 45 / 120 / 300 | Tempo máximo de espera por resposta, imagem e vídeo. |
| `VIDEO_POLL_INTERVAL_SECONDS` | 4 | Intervalo entre consultas ao estado do vídeo no serviço CLōD. |
| `MAX_RETRIES_PER_CANDIDATE` | 1 | Nova tentativa automática por candidato em erro transitório (0 a 3). |
| `RETRY_DELAY_SECONDS` | 0.6 | Espera antes da nova tentativa. |
| `COOLDOWN_MIN_SECONDS` / `COOLDOWN_MAX_SECONDS` | 20 / 3600 | Faixa do tempo de espera após cota esgotada (o app usa o tempo sugerido pelo provedor quando existe). |

Os limites diários de chat e imagem contam apenas requisições **bem-sucedidas** desde a meia-noite UTC; falhas de cota ou validação não consomem sua cota diária do app. Nos vídeos, a vaga do dia é reservada de forma atômica antes do envio ao CLōD (para nunca passar da cota gratuita nem em pedidos simultâneos) e é devolvida se a geração falhar. Vídeos com a chave do servidor usam o tipo `video` (limite por usuário + global); vídeos com a conta CLōD do próprio usuário usam o tipo `video_own` (3/dia por chave, com a chave identificada só por uma impressão digital HMAC-SHA256 em `api_requests.scope`, sem limite global), de modo que as duas cotas não se misturam. Cada reserva fica ligada ao vídeo (`videos.request_id`): se o servidor reiniciar no meio de uma geração, o vídeo vira `failed` (`interrupted`) e a reserva é devolvida, para o usuário não ficar com a cota cheia sem ter recebido o vídeo. Limites por minuto usam uma janela deslizante em memória (reiniciam se o servidor reiniciar).

### E-mail / Suporte (opcional)

| Variável | Descrição |
| --- | --- |
| `SMTP_HOST` | Servidor SMTP (ex.: `smtp.gmail.com`). |
| `SMTP_PORT` | Porta (padrão `587`). |
| `SMTP_USER` | Usuário/e-mail da conta que envia. |
| `SMTP_PASSWORD` | Senha de app do Gmail (não é a senha normal da conta). |
| `SMTP_FROM` | Remetente (padrão igual a `SMTP_USER`). |
| `SUPPORT_TO_EMAIL` | E-mail que recebe os tickets. |
| `SMTP_USE_TLS` | `true` (padrão) usa STARTTLS; `false` para servidor sem TLS. |

Sem essas variáveis o formulário continua funcionando: o ticket é gravado no banco com um protocolo (`#N`), a interface avisa claramente que o e-mail **não** foi enviado (sem expor nomes de variáveis técnicas ao visitante) e mostra um link para abrir uma issue no GitHub, que é o canal público de suporte do projeto.

### Outros

| Variável | Descrição |
| --- | --- |
| `JARVIS_SYSTEM_PROMPT` | Substitui o prompt de sistema padrão (opcional). |
| `PROXY_HEADERS` | `1`/`true` para confiar em `X-Forwarded-*` de um proxy reverso (use com `FORWARDED_ALLOW_IPS`, padrão `127.0.0.1`). |
| `SMTP_TIMEOUT_SECONDS` | Tempo máximo de conexão SMTP (padrão 20). |

---

## 6. Como testar

### 6.1 Testes automatizados (sem rede, sem gastar cota)

Na pasta `jarvis-ai`, com o ambiente virtual ativado:

```powershell
python -m pytest -q
```

Os testes usam provedores falsos e cobrem: bloqueio de acesso e login, acesso público sem senha (`JARVIS_OPEN_ACCESS`), login com Google (fluxo OAuth 2.0 com PKCE e state, troca de código simulada, sessão, logout, erros, modos de acesso e `/privacidade`), cookies, limite de tentativas, upload e análise de imagens (validação, privacidade, visão real e provedor sem visão), cabeçalhos de segurança, chat e histórico, fallback entre provedores, retry único em erro transitório, mensagem exata de cota esgotada, erros de conteúdo/autenticação, limites por minuto e diários, isolamento entre navegadores, imagens (sucesso, fallback, cota, bytes inválidos, download e exclusão), vídeos (fluxo assíncrono completo, idempotência, validação de MP4, download, limites por usuário e global, isolamento entre usuários, erros do CLōD sem vazar detalhes, retry de consulta, timeout, devolução da vaga em falha, exigência de login, interrupção no reinício e configuração por env), conta CLōD própria (normalização da chave, validação real/fake sem consumir cota, uso da chave no envio/consulta/download, cota `video_own` separada da global e bloqueio por usuário, recusa `auth` sem fallback e sem degradar o serviço, funcionamento sem `CLOD_API_KEY`, chave nunca presente em respostas/SQLite/logs, formato inválido e rota de validação protegida por login), Pollinations (sucesso, limite gratuito 402 com `retry_after`, mapeamento de erros, fallback Gemini → Pollinations e ativação/desativação), suporte (gravado, enviado, falha de SMTP e limite) e o roteador (cooldowns, ordem de candidatos, classificação de erros, concorrência). Nenhum teste automatizado comum acessa a internet.

Os testes ao vivo são **opcionais** e gastam cota real do provedor configurado no `.env`:

```powershell
$env:RUN_LIVE_TESTS = "1"; python -m pytest -q tests/test_live.py
```

### 6.2 Checklist manual pela interface

1. **Acesso:** abra `http://127.0.0.1:8000`; com `JARVIS_OPEN_ACCESS=true` o site abre direto, sem pedir código. (Com `JARVIS_OPEN_ACCESS=false` e código definido, digite um código errado — deve recusar — e depois o código do `.env`.)
2. **Chat:** envie "Olá, JARVIS!". A resposta deve aparecer em Markdown; o rodapé mostra provedor, modelo, tempo e tokens medidos (ou "uso não informado pelo provedor").
3. **Histórico:** a conversa aparece na barra lateral; recarregue a página (continua logado e a conversa é restaurada); crie um "Novo chat"; abra e exclua conversas.
4. **Voz:** toque em "Ouvir" em uma resposta e depois em "Parar" (ou no botão "Parar leitura" no painel). Abra as Configurações, escolha voz/velocidade e clique em "Testar voz". Toque no microfone (Chrome/Edge) e fale; o texto é transcrito para o campo — revise e envie.
5. **Configurações:** confira modelo selecionado, uso do dia, saúde dos provedores e "Sair".
6. **Imagens:** descreva uma cena e clique em "Gerar imagem". Se o provedor tiver cota, a imagem aparece, fica na galeria e pode ser baixada/excluída. Sem cota, deve aparecer um erro específico de imagem (não uma imagem falsa).
6.1. **Análise de imagem:** no chat, clique no clipe (ou cole uma imagem com Ctrl+V), escolha um PNG/JPG/WEBP de até 5 MB, escreva "O que aparece nesta imagem?" (ou deixe em branco) e envie. A imagem aparece no balão do usuário e a resposta deve descrever o conteúdo real da imagem; a mensagem seguinte mantém a imagem no contexto.
6.2. **Vídeos:** abra **Vídeos**, descreva uma cena e clique em "Gerar vídeo (5 s)". O painel mostra o progresso; em cerca de um minuto o vídeo aparece no player e na galeria, com áudio e duração de 5 s, podendo ser assistido, baixado ou excluído. A cota gratuita do dia aparece na lateral e no painel de uso; ao atingir 3 vídeos no dia (ou se `CLOD_API_KEY` não estiver configurada e nenhuma conta CLōD estiver conectada), a interface explica o motivo sem simular resultado.
6.3. **História em cenas:** depois do primeiro vídeo, a caixa **História em andamento** mostra o título, o número de cenas e o último quadro da história. Escreva o que acontece na próxima cena e clique em **Continuar história (cena N)** — o vídeo seguinte é enviado ao CLōD com o quadro inicial da cena anterior; a galeria e o resultado mostram "Cena N". Ao esgotar os 3 vídeos do dia, a história continua salva neste navegador: recarregue a página ou volte no dia seguinte (após 00:00 UTC) e escolha **Continuar história** ou **Começar do zero** (a nova história só substitui a atual quando o primeiro vídeo dela fica pronto; se a geração falhar, a história atual é mantida). Limpar os dados do navegador apaga a história local.
6.4. **Sua conta CLōD (opcional):** na seção **Vídeos**, clique no link `app.clod.io/auth`, entre ou crie a conta gratuita do CLōD, abra `app.clod.io/user/api-keys`, gere uma chave e cole no campo **Chave de API do CLōD**; clique em **Conectar** (ou pressione Enter). Uma chave válida deixa o painel como **Conectada**, a chave some do campo e fica somente no `localStorage` deste navegador; uma chave inválida mostra o erro sem conectar. Com a conta conectada, a cota exibida e usada passa a ser a da sua conta (3/dia, independente da cota do servidor), e os vídeos seguintes usam a sua chave. **Trocar chave** reabre o campo; **Desconectar** remove a chave do navegador e volta à cota do servidor. Recarregar a página mantém a conexão; sair da conta Google esconde a chave de outra conta no mesmo navegador.
7. **Suporte:** abra o FAQ e envie o formulário. Sem SMTP, deve dizer que o ticket foi registrado com protocolo, mas que o envio automático de e-mail não está ativo, e mostrar o link para abrir uma issue no GitHub. Com SMTP configurado, o texto só pode dizer "enviada" após aceite real do servidor.
8. **Celular:** reduza a janela ou abra no celular; o menu vira gaveta e o layout se adapta sem rolagem horizontal.

---

## 7. Geração de imagens e vídeos: como funciona e cotas reais

A geração é **real** e nada é simulado: o JARVIS envia a descrição ao provedor, valida os bytes mágicos da imagem recebida (PNG/JPEG/WebP) e só então salva em `data/generated/`. A interface só exibe a imagem depois disso.

### O que acontece com a configuração atual (chave gratuita do Gemini)

O chat do Gemini funciona, mas os modelos de imagem do Google (`gemini-3.1-flash-image`, `gemini-3.1-flash-lite-image`, `gemini-3-pro-image`, `gemini-2.5-flash-image`, etc.) responderam `429 RESOURCE_EXHAUSTED` com `limit: 0` no plano gratuito — **não há cota gratuita de imagem nessa conta**. Em vez de falhar ou fingir, o JARVIS:

1. tenta o Gemini (erro de cota; o provedor entra em espera por cerca de 1 hora, usando o tempo sugerido pelo próprio Google);
2. cai automaticamente para o **Pollinations** (`pollinations · flux`), que não precisa de chave e devolve uma imagem real gerada por difusão;
3. se o Pollinations também estiver no limite, devolve `429 image_quota_exhausted` com a mensagem específica de imagem e a estimativa de espera (`retry_after`).

**Teste real feito no desenvolvimento:** a descrição "Um farol solitário em um costão rochoso ao pôr do sol…" gerou em ~6,8 s um JPEG 768x768 válido, salvo, exibido e baixável. A chamada imediata seguinte (mesma rede) recebeu `429` com `retry_after` de ~40 s, coerente com o limite gratuito. A resposta também mostra "fallback usado" e a lista de tentativas (Gemini: cota; Pollinations: ok).

### Limites e características do Pollinations gratuito

- **1 imagem a cada 45 segundos por rede** (limite do próprio Pollinations, compartilhado por todos os usuários do JARVIS na mesma rede/servidor). Respeite o tempo indicado na mensagem de erro.
- Entrega em torno de **768x768** e pode incluir uma **pequena marca d'água** "pollinations.ai" no canto.
- É um **serviço público de terceiros**: a descrição da imagem é enviada a `image.pollinations.ai`. Não envie conteúdo sensível. Ele pode mudar de regras ou ficar indisponível sem aviso; por isso existe `POLLINATIONS_ENABLED=false`.
- Sem a variável no `.env`, ele fica **ativo por padrão**. Para desligar: `POLLINATIONS_ENABLED=false` e reinicie o servidor.
- Modelo configurável em `POLLINATIONS_IMAGE_MODEL` (padrão `flux`).

### Preferindo um provedor pago ou com cota

- **Gemini com faturamento/cota habilitada:** ative o faturamento no projeto do Google AI Studio ou use uma conta com cota para o modelo de imagem; mantenha `GEMINI_IMAGE_MODEL` definido. Ele é sempre tentado antes do Pollinations.
- **OpenAI (ou endpoint compatível):** configure `OPENAI_API_KEY` + `OPENAI_IMAGE_MODEL` (ou `CUSTOM_BASE_URL`, `CUSTOM_API_KEY` e `CUSTOM_IMAGE_MODEL`). Ficam antes do Pollinations na ordem padrão; o fallback só chega ao Pollinations se todos os anteriores falharem.
- **Desativar imagens por completo:** `POLLINATIONS_ENABLED=false`, `GEMINI_IMAGE_MODEL=` (vazio) e nenhum `*_IMAGE_MODEL` em outro provedor. A interface mostrará que o serviço não está configurado.

### Onde ficam as imagens

Imagens geradas ficam em `data/generated/` (ignorado pelo git) e só podem ser vistas/excluídas pelo mesmo navegador que as criou. O uso de imagens (quantidade, provedor, modelo, tempo) entra no painel de uso; tokens só são somados quando o provedor os informa (o Pollinations não informa).

### Análise de imagens no chat (visão real)

A análise é **real**, não simulada: a imagem enviada é decodificada, validada pelos bytes mágicos (PNG, JPG ou WEBP, até 5 MB), salva em `data/uploads/` e enviada ao modelo de visão como parte da conversa (Gemini via `Part.from_bytes`; provedores compatíveis via `image_url` com data URL).

- No chat, use o clipe (ou Ctrl+V) para anexar; escreva a pergunta ou deixe em branco para o JARVIS descrever a imagem.
- A imagem fica **privada do navegador** que a enviou (cookie `jarvis_client`); outro navegador recebe 404 mesmo sabendo o ID.
- O histórico reenvia no máximo as **2 imagens mais recentes** da conversa para controlar custo; as mais antigas continuam visíveis no histórico, mas viram só texto para o modelo.
- Apenas provedores com visão são tentados quando há imagem; se nenhum estiver configurado, o erro é `503 vision_not_configured`.
- Uploads com mais de 3 dias são removidos automaticamente (registro + arquivo), assim como os mais antigos quando o total passa de `MAX_UPLOAD_STORAGE_BYTES` (256 MB); o diretório é apagado em reinícios/deploys do plano gratuito. O limite de upload é 20 envios por minuto por navegador.

### Geração de vídeos curtos (CLōD · LTX 2.5)

A seção **Vídeos** gera clipes reais de **5 segundos com áudio** usando o modelo gratuito **LTX 2.5** (`clod/ltx-2p5`) do serviço **CLōD** (`https://api.clod.io/v1`). Nada é simulado: o JARVIS envia a descrição, acompanha o trabalho, baixa o MP4 autenticado, valida os bytes mágicos (`ftyp`) e só então exibe o vídeo.

- **Cota gratuita:** a conta CLōD oferece **3 vídeos grátis por dia**, renovados à meia-noite UTC. O JARVIS reserva cada vaga de forma atômica no SQLite antes de enviar o trabalho e limita **3 por dia em todo o servidor** (`DAILY_VIDEO_REQUESTS_GLOBAL=3`) e 3 por usuário na chave do servidor (`kind="video"`); pedidos simultâneos não conseguem passar do limite. Se a geração falhar (cota, política de conteúdo, indisponibilidade, timeout), a vaga do dia é devolvida. Os demais modelos de vídeo do CLōD são pagos — não são usados.
- **Conta CLōD própria (opcional):** quem conectar a própria conta CLōD na seção **Vídeos** passa a gerar com a chave dele, no tipo de cota `video_own` (**3/dia por chave, sem limite global** e sem consumir a cota do servidor — mesmo que a do servidor já tenha acabado no dia). A cota gratuita real é do usuário CLōD (3/dia por usuário CLōD, ou seja, por login): gerar outra chave na mesma conta não renova a cota e entrar com o mesmo e-mail/Google continua sendo o mesmo usuário; quem limita o usuário é o CLōD, e o contador local por chave é apenas uma proteção extra (impressão digital HMAC-SHA256 em `api_requests.scope`, nunca a chave). A interface não bloqueia a geração pelo contador local agregado (`own_remaining`); se uma chave já usou as 3 vagas do dia, o backend responde `429 daily_video_limit_user` explicando que a cota é por usuário CLōD (login). A chave é validada em `POST /api/videos/clod/validate` (não gasta cota) e enviada em `X-Clod-Key` no `POST /api/videos`; fica só em memória na tarefa do vídeo (envio, consultas e download), nunca é persistida nem logada e é redigida de detalhes de erro. Se o CLōD recusar a chave (401/403), o vídeo falha com código `auth`, mensagem específica pedindo outra chave em `app.clod.io/user/api-keys`, **sem** usar a chave do servidor como fallback e **sem** marcar o serviço do servidor como degradado. Na conexão (`POST /api/videos/clod/validate`), chave inválida (401) retorna `400 clod_key_rejected`; chave que autentica mas está restrita (403/402: preset somente leitura/faturamento, IP bloqueado, modelo não permitido, sandbox/orçamento esgotado, time ausente etc.) retorna `400 clod_key_restricted` com o motivo específico em vez do aviso genérico de copiar a chave. O servidor aceita gerar com a chave do usuário mesmo sem `CLOD_API_KEY` configurada (`GET /api/status` → `video.own_key_supported`). Quando o CLōD recusa a cota grátis do dia da conta do servidor, o backend marca o dia em memória (`/api/status` → `video.server_exhausted_today=true`) e responde `429 free_exhausted` sem chamar o CLōD de novo até a meia-noite UTC; o frontend guarda a mesma marca por conta (`jarvis.serverVideoExhausted.v1:<conta>`) para o contador não voltar a “3 de 3 restante(s)” após reinício do Render (SQLite efêmero). No frontend, a chave fica no `localStorage` (`jarvis.clodKey.v1:<e-mail da conta Google|local>`), nunca é exibida de novo, é limpa do campo ao conectar e removida do navegador em **Desconectar**; ao sair da conta, ela sai da memória mas permanece salva para a mesma conta no próximo acesso.
- **Assíncrono:** `POST /api/videos` devolve imediatamente o vídeo com estado `queued` (HTTP 200) e a geração roda em segundo plano no servidor; o frontend consulta `GET /api/videos/{id}` a cada 2,5 s e mostra progresso e tempo decorrido. Se o servidor reiniciar no meio de uma geração, os vídeos presos viram `failed` (`interrupted`) com aviso claro e a reserva diária ligada ao vídeo (`videos.request_id`) é devolvida, para o usuário não ficar com a cota cheia sem ter recebido o vídeo.
- **Arquivo e privacidade:** o MP4 é baixado pelo servidor (rota autenticada do CLōD) para `data/videos/` e servido por `GET /api/videos/{id}/file` somente ao mesmo usuário/navegador que o criou (com suporte a `Range`, necessário para o player, e `?download=1` para baixar). Outro usuário recebe 404. O vídeo pode ser excluído pela interface (registro + arquivo).
- **História em cenas (continuar no dia seguinte):** cada vídeo gerado na seção **Vídeos** é uma cena de uma história (título, número da cena, descrição e último quadro). Ao escolher **Continuar história**, o navegador envia em `story` o `id`, o `title`, o `scene_number` seguinte, a descrição da cena anterior (`previous_scene`) e o último quadro em `start_frame` (data URI JPEG de até 380 KB, validado pelos bytes mágicos e tamanho). O backend monta o prompt de continuação em inglês (instrução de continuidade + o texto do usuário + a cena anterior) e envia o quadro ao CLōD no campo `image`, ativando o image-to-video do LTX 2.5. Se o quadro estiver ausente ou inválido, a continuação funciona só pelo texto. Sem `start_frame`, a cena 1 é enviada como um vídeo comum. Escolher **Começar do zero** cria uma nova história (nova cena 1) que só substitui a anterior quando o vídeo fica pronto; falhas preservam a história atual.
- **Persistência da história:** título, cenas concluídas, última descrição e último quadro ficam no `localStorage` do próprio navegador (separados por conta Google ou visitante anônimo), não no servidor. Assim a história sobrevive a recargas, ao spin-down/redeploy do Render Free e à troca de dia — mas vale para este navegador/dispositivo: trocar de aparelho ou limpar os dados do navegador perde a história local. O servidor guarda apenas metadados da história junto ao vídeo (`story_id`, `story_title`, `scene_number`, `continued`) enquanto o banco local existir e o JPEG do último quadro em `data/video_frames/` (apagado com o vídeo ou em reinício/deploy).
- **Erros mapeados:** os códigos do CLōD (`free_requests_exhausted`, `insufficient_quota`, `free_allowance_unavailable`, `human_check_required`, `invalid_api_key`, `model_at_capacity`, `content_policy_violation`, entre outros) viram mensagens claras em português; detalhes técnicos ficam apenas nos eventos internos, com segredos sanitizados. A chave `CLOD_API_KEY` nunca sai do servidor. A resposta real `402 insufficient_quota` com “Your free videos for today are used up” — ou outra redação de cota grátis de vídeo esgotada, como “Free video limit reached”, “Daily free video allowance exhausted” ou “Out of free videos” — é tratada como limite diário com código `free_exhausted` (o mesmo do `429 free_requests_exhausted`), mensagem com a renovação à meia-noite UTC e, com chave própria, o aviso de que a cota é por usuário CLōD (3/dia por usuário CLōD) e outra chave na mesma conta não renova — não é confundida com falta de créditos; `free_allowance_unavailable`, `human_check_required` e “free capacity” (`model_at_capacity`) não são tratados como cota do dia esgotada. Se o `402 insufficient_quota` vier sem o texto de cota grátis, a mensagem da chave própria cobre os dois casos (sem créditos ou vídeos grátis de hoje usados), orienta a usar outra conta CLōD (outro e-mail/login) ou adicionar créditos em `app.clod.io` e mostra o detalhe original do CLōD sanitizado (sem a chave); o código continua `quota`. Com a conta CLōD do próprio usuário, a recusa (401/403) vira o código `auth` com a mensagem “A chave da sua conta CLōD foi recusada. Copie outra chave em app.clod.io/user/api-keys e conecte novamente na seção Vídeos.”, sem fallback e sem degradar o status do serviço do servidor; o frontend abre o formulário de troca de chave. Códigos de permissão/orçamento da chave própria (`budget_exceeded`, `apikey_budget_exceeded`, `project_budget_exceeded`, `free_allowance_unavailable`, `human_check_required`, saldo) têm mensagens próprias e continuam com código `quota`, sem marcar a conta como esgotada; somente `free_exhausted` marca a conta conectada como esgotada até a meia-noite UTC (`localStorage` `jarvis.clodExhausted.v2:<conta>`, limpo ao conectar, trocar ou desconectar a chave; a marca legada `v1`, gravada pela versão anterior em qualquer erro de cota, é ignorada e removida ao carregar a conexão), desabilita a geração e explica que a cota é do usuário CLōD (3/dia por usuário CLōD).
- **Limitações:** no plano gratuito do Render o disco é efêmero, então vídeos, quadros e a contagem diária local podem se perder em reinícios/deploys (a conta CLōD continua limitando a 3/dia e sem saldo não há cobrança; a história em si continua no navegador, com o último quadro local). A descrição do vídeo e o último quadro da cena anterior são enviados ao CLōD (`api.clod.io`); não envie conteúdo sensível. A geração costuma levar cerca de 1 minuto e pode falhar se o modelo estiver sobrecarregado. A chave da conta CLōD do usuário fica salva somente no navegador onde foi conectada (para usar em outro dispositivo ou navegador, conecte novamente lá): em computadores públicos ou compartilhados, clique em **Desconectar** ao terminar (ou use uma janela privada) e não conecte a chave em dispositivos de terceiros.

---

## 8. Voz no navegador

- A voz é 100% do navegador (Web Speech API), sem chaves ou custo de API.
- **Leitura (TTS):** `speechSynthesis`, com vozes instaladas no sistema/navegador, velocidade ajustável, leitura em trechos e botão de parar. Se não houver vozes ou síntese, a interface avisa e o texto continua disponível.
- **Microfone (STT):** `SpeechRecognition`/`webkitSpeechRecognition` (Chrome e Edge no desktop e Android; Safari com suporte parcial). O áudio é processado pelo navegador. **Precisa de contexto seguro**: `http://localhost`/`http://127.0.0.1` ou `https://`. Em `http://` com IP de rede, o microfone não é liberado pelo navegador — a interface mostra um aviso e você pode digitar normalmente.
- O JARVIS **não envia** a fala automaticamente: a transcrição vai para o campo de texto para revisão.
- Firefox tem suporte limitado a reconhecimento de fala; a leitura por voz costuma funcionar. Nesses casos o app degrada com aviso, sem quebrar.

---

## 9. Suporte por e-mail (Gmail)

1. Na conta Google que vai enviar, ative a **verificação em duas etapas**.
2. Gere uma **Senha de App** (Conta Google → Segurança → Senhas de app). Use essa senha de 16 caracteres em `SMTP_PASSWORD`; **não** use a senha normal da conta.
3. No `.env`:

   ```env
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_USER=seu.email@gmail.com
   SMTP_PASSWORD=sua_senha_de_app
   SMTP_FROM=seu.email@gmail.com
   SUPPORT_TO_EMAIL=seu.email@gmail.com
   SMTP_USE_TLS=true
   ```

4. Reinicie o servidor. O rodapé do formulário muda para indicar que o e-mail está configurado.

Comportamento do endpoint `POST /api/support`:

- `status: "sent"` e `email_sent: true` **somente** depois que o servidor SMTP aceita a mensagem.
- `status: "email_failed"` e `email_sent: false` se o SMTP recusar (o ticket é mantido no banco com o erro, visível apenas no servidor; a interface não diz "enviada").
- `status: "stored"` e `email_sent: false` se o SMTP não estiver configurado. A resposta não cita nomes de variáveis técnicas e a interface mostra um link para abrir uma issue no GitHub.
- O erro técnico do SMTP fica salvo só no banco local; a resposta à interface é genérica e segura.
- Limite: `DAILY_SUPPORT_PER_HOUR` mensagens por hora por navegador e tamanho máximo de 120 caracteres no assunto e 4.000 na mensagem.

---

## 10. Segurança e privacidade

- **Login com Google (recomendado em produção):** com `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` e `JARVIS_REQUIRE_GOOGLE_LOGIN=true`, todas as rotas `/api/*` exigem uma conta Google autenticada. O fluxo é OAuth 2.0 / OpenID Connect do tipo *authorization code* com **PKCE (S256)** e `state` de uso único guardado em cookie assinado `jarvis_oauth_state` (10 minutos, `HttpOnly`, `SameSite=Lax`, caminho `/api/auth/google`). A troca do código pelo token e a leitura do perfil (`sub`, `email`, `name`, `picture` com escopos `openid email profile`) acontecem somente no backend; nenhum token do Google é enviado ao navegador nem gravado no banco. O JARVIS cria sua própria sessão `jarvis_session` assinada (HMAC-SHA256, formato `google:<id>:<expiração>`, 14 dias, `HttpOnly`, `SameSite=Lax`, `Secure` em HTTPS) e vincula o cookie `jarvis_client` ao cliente estável da conta, para que conversas, imagens e limites fiquem na conta. O logout apaga a sessão e gera um novo cliente anônimo. E-mails não verificados são recusados. Contas ficam na tabela `users` (identificador da conta Google, nome, e-mail, foto, cliente, datas de criação e último login). Se as credenciais não estiverem configuradas, o servidor bloqueia com `503 google_not_configured` sem liberar acesso.
- **Acesso público:** com `JARVIS_OPEN_ACCESS=true` (e sem login Google obrigatório), o site é aberto para qualquer pessoa, sem senha; o login por código é recusado com `400 access_not_required` e "Sair" não bloqueia o acesso. Se o login com Google estiver configurado, o botão "Entrar com Google" também aparece e, ao sair, o acesso público continua sem expor a conta. O acesso continua protegido pelos limites por minuto/dia por navegador e pelo limite diário global do servidor.
- **Código de acesso (opcional):** com `JARVIS_OPEN_ACCESS=false`, `JARVIS_REQUIRE_GOOGLE_LOGIN=false` e `JARVIS_ACCESS_CODE` definido, todas as rotas `/api/*` (exceto `/api/health` e `/api/auth/*`) exigem um cookie de sessão `jarvis_session` assinado (HMAC-SHA256), `HttpOnly`, `SameSite=Lax` e `Secure` quando a requisição é HTTPS (direta ou via proxy). A sessão dura 14 dias; "Sair" a apaga. Se o login com Google também estiver configurado, ele funciona como alternativa ao código.
- **Precedência dos modos de acesso:** `JARVIS_REQUIRE_GOOGLE_LOGIN=true` → exige conta Google; senão `JARVIS_OPEN_ACCESS=true` → acesso público; senão `JARVIS_ACCESS_CODE` → código; senão modo local (`127.0.0.1`/`::1`).
- **Modo local:** com acesso aberto desligado e sem `JARVIS_ACCESS_CODE`, apenas requisições diretas de loopback (`127.0.0.1`/`::1`) sem cabeçalhos de proxy são autenticadas. Qualquer acesso remoto recebe a orientação para configurar o código ou `JARVIS_OPEN_ACCESS=true`.
- **Limite de login:** tentativas por IP limitadas (`LOGIN_RATE_LIMIT_PER_10MIN`), com resposta `429` e `Retry-After`.
- **Isolamento por navegador:** cada navegador recebe um cookie `jarvis_client` assinado; conversas, imagens geradas, imagens enviadas para análise e cotas diárias são isolados por ele. Conhecer o ID de uma conversa, imagem ou upload de outro navegador não permite acessá-lo.
- **Validação:** todos os corpos passam por Pydantic com limites de tamanho e padrões; o corpo bruto é limitado a 64 KB (HTTP 413 acima disso), exceto `POST /api/uploads`, que aceita até o necessário para uma imagem de até 5 MB em base64 (~6,7 MB). Imagens enviadas são validadas pelos bytes reais (PNG/JPG/WEBP); mensagens e prompts são normalizados.
- **Cabeçalhos:** `Content-Security-Policy` restritiva (sem scripts/estilos inline), `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`; respostas de API com `Cache-Control: no-store`.
- **Sem vazamento de segredos:** chaves ficam só no `.env` do backend; o frontend não as recebe; erros de provedores são sanitizados antes de aparecer na interface, no painel de status ou nos logs (chaves, tokens e cabeçalhos conhecidos são redigidos).
- **Arquivos gerados e uploads:** o nome vem de um UUID e o tipo é detectado pelos bytes reais (PNG/JPEG/WebP); o download usa apenas o nome de arquivo interno, sem caminhos fornecidos pelo usuário. Uploads de análise são privados por navegador e removidos após 3 dias.
- **Documentação interativa desativada:** `/docs`, `/redoc` e `/openapi.json` retornam 404.
- **Dados:** tudo fica em `data/jarvis.db`, `data/generated/` e `data/uploads/` no servidor; não há telemetria externa além das chamadas aos provedores de IA (incluindo as imagens anexadas enviadas ao provedor com visão), ao SMTP configurado e, quando nenhum outro provedor de imagem consegue gerar, ao Pollinations (`image.pollinations.ai`), que recebe apenas a descrição da imagem.
- **Aplicativo Android (opcional):** o APK em `/download/android` é um *Trusted Web Activity* (TWA) gerado pelo Bubblewrap oficial (Google Chrome Labs) e assinado pelo JARVIS AI. Ele não tem servidor, telemetria ou coleta de dados próprios: apenas abre o site oficial em tela cheia dentro do Chrome, com as mesmas regras desta política e desta seção. O manifesto Android não declara nenhuma permissão perigosa ou de acesso ao aparelho (a única permissão é a interna `DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION`, do AndroidX); o microfone do ditado é usado pelo próprio Chrome, só quando a pessoa toca no botão do chat. O certificado público e o SHA-256 do APK ficam publicados em `/app` para conferência.

### Antes de publicar (recomendado)

1. Defina `JARVIS_SECRET_KEY` aleatória de 64 caracteres hex. Para exigir conta Google, use `JARVIS_REQUIRE_GOOGLE_LOGIN=true` com `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` e `GOOGLE_REDIRECT_URI`; para acesso por código, use `JARVIS_OPEN_ACCESS=false` com `JARVIS_ACCESS_CODE` forte; para acesso público livre, use `JARVIS_OPEN_ACCESS=true`.
2. Sirva por **HTTPS** (proxy reverso ou plataforma) para proteger cookies e microfone.
3. Atrás de proxy reverso, rode com `PROXY_HEADERS=1` e `FORWARDED_ALLOW_IPS` apontando para o IP do proxy (ex.: `127.0.0.1`), para que IP real e HTTPS sejam reconhecidos corretamente.
4. Não versione o `.env`; em plataformas, cadastre as variáveis no painel de segredos.
5. Use **um único worker/processo** (o padrão do `run.py`): os limitadores por minuto e o SQLite são locais ao processo.

---

## 11. Publicação (como colocar no ar)

> O projeto já está publicado no Render (plano gratuito) em **https://jarvis-ai-q8vm.onrender.com**. As opções abaixo servem para publicar em outro lugar, migrar ou ativar recursos pagos.

### Opção A — Docker (qualquer servidor ou plataforma)

O `Dockerfile` já embute o app, expõe a porta 8000 e usa `/app/data` como volume. O `docker-entrypoint.py` inicia como root apenas para ajustar o dono do volume persistente montado pela plataforma e logo reduz privilégios para o usuário sem privilégios `jarvis` antes de executar o servidor.

```bash
cd jarvis-ai
docker build -t jarvis-ai .
docker run -d --name jarvis-ai -p 8000:8000 \
  --env-file .env \
  -e HOST=0.0.0.0 \
  -v jarvis_data:/app/data \
  --restart unless-stopped \
  jarvis-ai
```

- O volume `jarvis_data` preserva banco, imagens e (se você não definir `JARVIS_SECRET_KEY` no ambiente) as sessões.
- Se houver um proxy reverso **na frente** do contêiner (Nginx, Traefik, Caddy), acrescente `-e PROXY_HEADERS=1 -e FORWARDED_ALLOW_IPS=<IP-ou-sub-rede-do-proxy>`; sem proxy, não ative `PROXY_HEADERS`.
- O `.dockerignore` impede que `.env`, `data/` e testes entrem na imagem.
- A imagem Docker foi construída e executada com sucesso em ambiente Linux (Railway) usando este `Dockerfile`; localmente o Docker não estava instalado, então o comando de inicialização validado é o mesmo do contêiner (`python run.py`).

### Opção B — Render (recomendado, com `render.yaml`)

O projeto inclui um **Blueprint** (`render.yaml`) que já configura o serviço Docker, o health check, as variáveis não secretas e o `JARVIS_SECRET_KEY` gerado aleatoriamente pela plataforma. A configuração padrão usa o **plano gratuito (`plan: free`)**, com endereço permanente `https://<nome>.onrender.com` e sem custo.

1. Envie o projeto para um repositório no GitHub — público (recomendado para projetos open source) ou privado, se preferir. O `.gitignore` já protege `.env` e `data/`. O repositório oficial deste projeto está em **https://github.com/marulumetemp-lang/jarvis-ai**; use-o como fork ou modelo.
2. No Render, clique em **New → Blueprint Instance**, conecte o repositório e aplique o blueprint.
3. O blueprint já define `JARVIS_OPEN_ACCESS=false`, `JARVIS_REQUIRE_GOOGLE_LOGIN=true` e `GOOGLE_REDIRECT_URI=https://jarvis-ai-q8vm.onrender.com/api/auth/google/callback` (ajuste o domínio se o seu serviço tiver outro nome). Quando o Render pedir os valores das variáveis marcadas com `sync: false`, informe:
   - `GEMINI_API_KEY`: sua chave do Google AI Studio.
   - `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET`: credenciais do cliente OAuth 2.0 (Aplicativo da Web) do Google Cloud, com a URI de redirecionamento `https://<seu-servico>.onrender.com/api/auth/google/callback` cadastrada.
   - `JARVIS_SECRET_KEY` é gerado automaticamente pelo Render; não precisa preencher.
   - (Opcional) para acesso público sem login, use `JARVIS_REQUIRE_GOOGLE_LOGIN=false` e `JARVIS_OPEN_ACCESS=true`; para exigir código, `JARVIS_REQUIRE_GOOGLE_LOGIN=false`, `JARVIS_OPEN_ACCESS=false` e `JARVIS_ACCESS_CODE` forte.
4. **Limitações do plano gratuito:** o Render "dorme" o serviço após cerca de 15 minutos sem acessos (o primeiro acesso depois disso demora ~30–60 s para acordar) e o sistema de arquivos é efêmero: conversas e imagens podem se perder em reinícios ou deploys (as sessões continuam válidas porque `JARVIS_SECRET_KEY` é fixa). Para manter os dados entre reinícios, use o plano pago (`plan: starter`) e descomente o bloco `disk` (disco de 1 GB em `/app/data`) no `render.yaml`; o `docker-entrypoint.py` ajusta o dono desse disco para o usuário `jarvis` antes de iniciar o app.
5. Não defina `PORT` manualmente: a plataforma injeta a porta e o `run.py` a lê. Não use mais de uma instância/worker: o SQLite e os limitadores são locais ao processo.
6. Depois do deploy, acesse o endereço `https://<nome>.onrender.com` (com o login Google ativo, o site mostra o botão "Entrar com Google") e faça o checklist pós-publicação abaixo.

> Alternativa sem Blueprint: crie um **Web Service** manualmente com **Runtime: Docker**, **Health Check Path: `/api/health`** e cadastre as variáveis do `.env` mais `HOST=0.0.0.0`, `PROXY_HEADERS=1`, `FORWARDED_ALLOW_IPS=*`, `JARVIS_DATA_DIR=/app/data` e `JARVIS_SECRET_KEY` fixa. Para dados persistentes, adicione um **Persistent Disk** em `/app/data` (plano pago).

### Opção C — Railway

1. Crie um projeto a partir do repositório; o Railway detecta o `Dockerfile` automaticamente (ou configure o comando de start `python run.py`).
2. Cadastre as variáveis do `.env` nas configurações do serviço; use `HOST=0.0.0.0` (evita problemas caso a plataforma injete um valor como `[::]`), `PROXY_HEADERS=1` e `JARVIS_OPEN_ACCESS=true` para acesso público. O `PORT` é injetado pela plataforma.
3. Anexe um **Volume** montado em `/app/data` para persistir banco e imagens (sem volume, os dados somem a cada deploy). O `docker-entrypoint.py` ajusta automaticamente o dono do volume.
4. Gere o domínio público e acesse (com `JARVIS_OPEN_ACCESS=true` não é pedido código; com `false`, use o código definido).

### Opção D — VPS Linux (Ubuntu/Debian) com Nginx + HTTPS

```bash
# 1) Usuário de serviço, código e ambiente
sudo useradd --system --create-home --shell /usr/sbin/nologin jarvis
sudo mkdir -p /opt/jarvis-ai && sudo chown jarvis:jarvis /opt/jarvis-ai
# envie a pasta jarvis-ai (sem .env, .venv e data) para /opt/jarvis-ai
sudo -u jarvis bash -c 'cd /opt/jarvis-ai && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && cp .env.example .env'
sudo -u jarvis nano /opt/jarvis-ai/.env   # preencha as chaves, o acesso (aberto ou por código) e o SMTP
```

O `.env` não precisa de `HOST`/`PORT`: o systemd define `HOST=127.0.0.1` e `PORT=8000` (veja abaixo). Rode o app atrás do Nginx com um serviço systemd (`/etc/systemd/system/jarvis-ai.service`):

```ini
[Unit]
Description=JARVIS AI
After=network.target

[Service]
User=jarvis
Group=jarvis
WorkingDirectory=/opt/jarvis-ai
EnvironmentFile=/opt/jarvis-ai/.env
Environment=HOST=127.0.0.1
Environment=PORT=8000
Environment=PROXY_HEADERS=1
Environment=FORWARDED_ALLOW_IPS=127.0.0.1
ExecStart=/opt/jarvis-ai/.venv/bin/python run.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now jarvis-ai
```

Nginx (`/etc/nginx/sites-available/jarvis-ai`) + HTTPS com Certbot:

```nginx
server {
    listen 80;
    server_name seu-dominio.com;

    client_max_body_size 1m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 180s;
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/jarvis-ai /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo apt install certbot python3-certbot-nginx
sudo certbot --nginx -d seu-dominio.com
```

- O `proxy_read_timeout 180s` cobre a geração de imagens (até 120s no backend).
- Com HTTPS, o microfone funciona no navegador e os cookies saem com `Secure` automaticamente.
- Faça backup de `data/` (ou do volume) — é lá que ficam conversas, imagens e tickets.

### Opção E — Aplicativo Android (TWA) no próprio site

O JARVIS também pode ser instalado como app no Android. O APK oficial fica em `static/download/jarvis-ai-android.apk` e é servido publicamente em `GET /download/android`; a página pública `GET /app` (link **Baixar app Android** na tela de acesso, no ícone do topo e no menu lateral) mostra versão, tamanho, SHA-256, requisitos e instruções de instalação. O aplicativo é um **Trusted Web Activity (TWA)** gerado com o Bubblewrap oficial (`@bubblewrap/cli`): abre o próprio site em tela cheia dentro do Chrome, sem permissões perigosas (o manifesto só traz a permissão interna `DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION`, do AndroidX) e sem código nativo próprio.

- Pacote `com.daniel.jarvisai` · versão `1.0.0` (código 1) · Android 7.0+ (minSdk 24) · target/compile API 36 · assinado com chave própria.
- Rotas públicas (não passam pelo login Google): `/manifest.webmanifest`, `/.well-known/assetlinks.json`, `/app` e `/download/android`. O download envia `Content-Type: application/vnd.android.package-archive`, `Content-Disposition: attachment` e o cabeçalho `X-Checksum-SHA256`.
- O `/.well-known/assetlinks.json` publica o pacote e a impressão digital SHA-256 do certificado de assinatura (a variável `ANDROID_ASSETLINKS_FINGERPRINTS`, com digitais separadas por vírgula, acrescenta outras); é isso que faz o Chrome abrir o site em tela cheia sem barra de endereço.
- O `keystore.properties`, a chave privada de assinatura e o projeto Bubblewrap ficam **fora do repositório**. Guarde backup dos dois primeiros: toda atualização futura precisa da mesma chave para instalar por cima da versão anterior.
- Para publicar uma nova versão: aumente `appVersion`/`appVersionCode` no `twa-manifest.json`, rode `bubblewrap build --skipPwaValidation` (com `BUBBLEWRAP_KEYSTORE_PASSWORD` e `BUBBLEWRAP_KEY_PASSWORD` no ambiente), copie `app-release-signed.apk` para `static/download/jarvis-ai-android.apk` e ajuste `ANDROID_APP_VERSION` em `app/android_app.py`.

### Checklist pós-publicação

- [ ] `https://seu-endereco/api/health` responde `{"status":"ok",...}`.
- [ ] `GET /api/auth/status` mostra `google_login_required: true`, `required: true`, `authenticated: false` e `account: null` antes do login (ou `open_access: true` no modo público).
- [ ] Sem cookie de sessão, `GET /api/status` responde `200` com acesso público, ou `401` com login ativo.
- [ ] Com login Google ativo, o botão "Entrar com Google" leva ao Google, o retorno cria a sessão e o chip da conta aparece no topo; "Sair" encerra a sessão e volta ao botão de entrar.
- [ ] Com login por código ativo (`JARVIS_ACCESS_CODE`), o código correto entra e o cookie aparece como `HttpOnly`/`Secure`.
- [ ] A página `/privacidade` abre e o link do rodapé/tela de acesso funciona.
- [ ] Upload e análise de imagem: anexe uma imagem e confirme que a resposta descreve o conteúdo real.
- [ ] Uma mensagem de chat real responde e mostra uso medido quando informado.
- [ ] O painel de configurações mostra os provedores configurados corretamente e não exibe chaves.
- [ ] Imagens: com um provedor de imagem com cota, gera e baixa; sem cota, mostra o erro específico.
- [ ] Suporte: ticket aparece no banco e e-mail chega (se SMTP configurado).
- [ ] Logs do servidor não contêm chaves nem o `.env`.

---

## 12. Erros comuns e solução

| Sintoma | Causa provável | Solução |
| --- | --- | --- |
| `401 unauthorized` em todas as rotas | Apenas com login ativo (`JARVIS_REQUIRE_GOOGLE_LOGIN=true`, `JARVIS_OPEN_ACCESS=false` ou código): sem login ou cookie de sessão inválido/expirado. | Faça login novamente. Se reiniciou o servidor sem `JARVIS_SECRET_KEY`, as sessões antigas caem: defina uma chave fixa. Para acesso público, use `JARVIS_OPEN_ACCESS=true` (e `JARVIS_REQUIRE_GOOGLE_LOGIN=false`). |
| `503 google_not_configured` | `JARVIS_REQUIRE_GOOGLE_LOGIN=true` sem `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET`. | Cadastre as credenciais do cliente OAuth 2.0 no `.env`/painel e reinicie, ou desligue `JARVIS_REQUIRE_GOOGLE_LOGIN`. |
| Tela do Google mostra `redirect_uri_mismatch` | A URI de retorno não está cadastrada exatamente no cliente OAuth (protocolo, domínio, porta e caminho `/api/auth/google/callback`). | Cadastre a URI em **Google Cloud → Google Auth Platform → Clientes → URIs de redirecionamento autorizados** e confira `GOOGLE_REDIRECT_URI`. |
| Google mostra "app não verificado" | App OAuth em modo "Testando" ou escopos não aprovados. | Publique o app como "Em produção" (escopos `openid email profile` não exigem verificação) e use uma conta com 2FA ativa para gerenciar o projeto. |
| `/?auth_error=invalid_state` ao voltar do Google | Retorno demorou mais de 10 minutos, cookie `jarvis_oauth_state` foi bloqueado ou a URI de retorno mudou entre iniciar e concluir. | Tente entrar novamente; verifique se cookies estão habilitados e se `JARVIS_SECRET_KEY` não mudou entre reinícios. |
| `503 access_not_configured` no navegador | `JARVIS_OPEN_ACCESS` desligado, `JARVIS_ACCESS_CODE` vazio e acesso não é local direto (ou há cabeçalho de proxy). | Defina `JARVIS_OPEN_ACCESS=true` (acesso público) ou `JARVIS_ACCESS_CODE` no `.env`/painel e reinicie. |
| `503 vision_not_configured` ao analisar imagem | Nenhum provedor configurado aceita imagens (ex.: só há provedor texto ou `OPENAI_VISION=false`). | Configure `GEMINI_API_KEY` ou um provedor compatível com visão (`OPENAI_VISION=true`); o texto puro continua funcionando. |
| Upload de imagem recusado (`413`/`422`) | Arquivo maior que 5 MB, formato fora de PNG/JPG/WEBP ou base64 inválido. | Reduza a imagem (até 5 MB) e envie em PNG, JPG ou WEBP. |
| `429 too_many_attempts` no login | Muitas tentativas erradas por IP. | Aguarde o tempo indicado em `Retry-After` (até 10 minutos) ou reinicie o servidor localmente. |
| Chat retorna `429 quota_exhausted` com a mensagem longa de cotas | Todos os provedores configurados estão sem cota ou em espera. | Aguarde a renovação ou configure outro provedor com cota (`OPENAI_API_KEY`, `GROQ_API_KEY`, etc.) e reinicie. |
| `503 ai_not_configured` no chat | Nenhum provedor de chat configurado (chave ausente ou provedor só de imagem). | Preencha `GEMINI_API_KEY` (ou outro) no `.env` e reinicie. |
| `503 provider_auth_failed` / `image_auth_failed` | Chave inválida, revogada ou modelo indisponível para a conta. | Confira a chave e o nome do modelo no `.env`; teste a chave no provedor. |
| Resposta do chat cita "modelo não encontrado" / 404 de modelo | Modelo descontinuado ou nome incorreto (ex.: modelos antigos 2.5 do Gemini podem não estar disponíveis para contas novas). | Use o modelo padrão do `.env.example` (`gemini-3.5-flash-lite`) ou escolha outro no seletor de modelos. |
| Imagem retorna `429 image_quota_exhausted` | Todos os provedores de imagem sem cota ou em espera: Gemini grátis com `limit: 0` e Pollinations no intervalo gratuito (1 imagem a cada 45 s por rede). | Aguarde o `retry_after` indicado (até ~45 s para o Pollinations) e tente de novo; para gerar sem intervalo, habilite cota no Gemini ou configure `OPENAI_IMAGE_MODEL`/`CUSTOM_IMAGE_MODEL`. |
| Imagem retorna `503 image_unavailable` | Serviços de imagem temporariamente indisponíveis ou rede sem acesso a `image.pollinations.ai` (e sem outro provedor de imagem com cota). | Verifique a conexão de saída do servidor, tente novamente em instantes ou configure outro provedor de imagem. |
| Imagem não sai do Pollinations ou não quero usar serviço de terceiros | `POLLINATIONS_ENABLED=true` (padrão) e nenhum provedor de imagem anterior com cota. | Defina `POLLINATIONS_ENABLED=false` e configure um provedor próprio (Gemini com cota/OpenAI-compatível). |
| `503 image_not_configured` | Nenhum provedor com modelo de imagem habilitado (inclusive com `POLLINATIONS_ENABLED=false`). | Defina `GEMINI_IMAGE_MODEL`, um `*_IMAGE_MODEL` de outro provedor ou reative `POLLINATIONS_ENABLED=true`. |
| `502 invalid_image` | O provedor respondeu algo que não era imagem válida. | Tente novamente; se persistir, troque de modelo/provedor de imagem. |
| Resposta sem contagem de tokens | O provedor não retornou metadados de uso. | É apenas informativo: a resposta é válida, o app não inventa contadores e não soma tokens nesse caso. |
| Botão do microfone desabilitado ou "não suportado" | Navegador sem `SpeechRecognition` (ex.: Firefox) ou página em `http://` fora de localhost. | Use Chrome/Edge em `localhost` ou publique com HTTPS; digite o texto como alternativa. |
| Nenhuma voz na leitura | Sistema sem vozes instaladas ou síntese bloqueada pelo navegador. | Instale vozes/idiomas no sistema, interaja com a página antes de ouvir (política de autoplay) ou use outro navegador. |
| Suporte: "envio automático de e-mail não está ativo neste servidor" | Variáveis `SMTP_*`/`SUPPORT_TO_EMAIL` ausentes. | Configure o Gmail com Senha de App (seção 9) e reinicie. O ticket já ficou registrado no banco (no plano free do Render, sem disco persistente, ele pode se perder em reinícios/deploys). Enquanto isso, o formulário oferece abrir uma issue no GitHub. |
| Suporte: "falhou ao enviar o e-mail" | Credenciais SMTP erradas, senha normal em vez de Senha de App, TLS/porta incorretos ou rede bloqueando. | Verifique `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_PORT` (587 com `SMTP_USE_TLS=true`) e veja o erro salvo no ticket (tabela `support_tickets`, campo `email_error`). |
| "Endereço já em uso" ao iniciar | Porta 8000 ocupada. | `$env:PORT="8001"; python run.py` ou encerre o processo anterior. |
| Interface pede login mesmo com o código certo | `.env` não foi recarregado (servidor antigo) ou `JARVIS_ACCESS_CODE` tem espaços. | Reinicie o servidor; evite espaços/aspas desnecessárias no valor. |
| Quero começar do zero | Dados de teste em `data/`. | Pare o servidor e apague `data/jarvis.db*` e `data/generated/`. |

Logs: o servidor registra início, provedores configurados, erros tratados e requisições HTTP no console (Uvicorn). Eventos de falha dos provedores (com mensagem sanitizada) ficam na tabela `events` do SQLite.

---

## 13. Resumo da API (somente para manutenção)

Todas as respostas de erro seguem `{"error": {"code": "...", "message": "...", "retry_after"?: número, "details"?: [...]}}`.

| Método e rota | Acesso | Função |
| --- | --- | --- |
| `GET /api/health` | Público | Verificação de saúde. |
| `GET /api/auth/status` | Público | Diz se o acesso é exigido, se a sessão é válida, se o login Google está disponível/obrigatório e a conta atual (`account`: `{name, email}` ou `null`). |
| `POST /api/auth/login` | Público (limitado) | `{"code": "..."}` → cria cookie `jarvis_session` (modo por código). |
| `GET /api/auth/google/start` | Público (limitado) | Inicia o login com Google: grava `jarvis_oauth_state` e redireciona para `accounts.google.com` com PKCE S256. |
| `GET /api/auth/google/callback` | Público (retorno do Google) | Troca o código pelo perfil, cria/atualiza a conta e define `jarvis_session` + `jarvis_client`; em erro redireciona para `/?auth_error=...`. |
| `POST /api/auth/logout` | Público | Apaga a sessão e (se havia conta Google) gera um novo cliente anônimo. |
| `GET /privacidade` | Público | Página HTML com a política de privacidade. |
| `GET /app` | Público | Página de download do app Android com versão, tamanho, SHA-256 e instruções. |
| `GET /manifest.webmanifest` | Público | Manifest PWA/TWA do JARVIS (`application/manifest+json`). |
| `GET /.well-known/assetlinks.json` | Público | Digital Asset Links do app Android (pacote + digitais SHA-256 do certificado). |
| `GET /download/android` | Público | Entrega o APK assinado (`application/vnd.android.package-archive`) com `X-Checksum-SHA256`; 404 `apk_not_found` se ausente. |
| `GET /api/status` | Sessão | Provedores, serviços, limites, uso medido do dia. |
| `GET /api/models` | Sessão | Modelos de chat e imagem disponíveis por provedor. |
| `POST /api/chat` | Sessão | `{"message", "conversation_id"?, "provider"?, "model"?, "image_id"?}`. |
| `POST /api/uploads` | Sessão | `{"image_base64": "data:image/png;base64,..." ou base64 puro, "file_name"?}` → `{"upload": {"id", "file_name", "mime", "size_bytes", "url"}}` (PNG/JPG/WEBP até 5 MB). |
| `GET /api/uploads/{id}/file` | Sessão | Entrega a imagem enviada (somente para o mesmo navegador que a enviou). |
| `GET /api/conversations` | Sessão | Lista conversas do navegador. |
| `GET/PATCH/DELETE /api/conversations/{id}` | Sessão | Detalhe, renomear (`{"title"}`), excluir. |
| `POST /api/images` | Sessão | `{"prompt"}` → gera imagem real. |
| `GET /api/images` | Sessão | Galeria do navegador. |
| `GET /api/images/{id}/file` | Sessão | Entrega o arquivo (`?download=1` força download). |
| `DELETE /api/images/{id}` | Sessão | Exclui registro e arquivo. |
| `POST /api/videos` | Sessão | `{"prompt", "story"?}` → reserva uma vaga da cota diária e enfileira um vídeo de 5 s (`queued`); devolve `{"video": {...}}`. `story` é opcional: `{"id", "title", "scene_number"?, "start_frame"?, "previous_scene"?}`; a partir da cena 2 o quadro inicial (data URI JPEG/PNG/WebP até 380 KB) vai ao CLōD como `image` e o prompt ganha a instrução de continuação. Cabeçalho opcional `X-Clod-Key` com a chave da conta CLōD do usuário (16–1024 caracteres ASCII imprimíveis): usa a chave só em memória para este vídeo, cota `video_own` (3/dia por usuário, sem limite global) e nunca a persiste; formato inválido → `400 invalid_clod_key`; recusa do CLōD → vídeo `failed` com `error.code="auth"` sem fallback para a chave do servidor. Corpo limitado a ~585 KB só nesta rota. |
| `POST /api/videos/clod/validate` | Sessão | `{"api_key": "..."}` → valida a chave da conta CLōD do usuário com `GET /v1/videos?limit=1` sem gerar vídeo nem consumir cota; `200 {"valid": true}`; `400 clod_key_rejected` (chave inválida: 401 ou `invalid_api_key`); `400 clod_key_restricted` (chave autentica mas restrita: preset sem permissão de API, IP bloqueado, modelo não permitido, sandbox/orçamento esgotado, time ausente etc., com a mensagem específica); `400 invalid_clod_key` (formato); `429 rate_limited` (6/min por cliente); `503 clod_validation_unavailable`. Cota grátis do dia esgotada (402/429) não invalida a chave. Nunca responde `401` e não devolve a chave. |
| `GET /api/videos` | Sessão | Lista os vídeos não falhos do usuário (até 24 recentes), com `story_id`, `story_title`, `scene_number` e `continued`. |
| `GET /api/videos/{id}` | Sessão | Estado do vídeo (`queued`, `processing`, `ok`, `failed`), progresso, metadados, URL do arquivo e, quando `ok`, `frame_url` do último quadro. |
| `GET /api/videos/{id}/file` | Sessão | Entrega o MP4 validado (`?download=1` força download; suporta `Range`). |
| `GET /api/videos/{id}/frame` | Sessão | Entrega o último quadro do vídeo em JPEG (para continuar a história); 404 se o quadro não foi extraído. |
| `DELETE /api/videos/{id}` | Sessão | Exclui registro, MP4 e último quadro (409 enquanto estiver em geração). |
| `POST /api/support` | Sessão | `{"subject", "message", "email"?}` → registra ticket e tenta enviar por SMTP. |

A documentação interativa (`/docs`, `/openapi.json`) fica desativada de propósito.

---

## 14. Limitações conhecidas

- **Sem streaming:** a resposta chega completa; a interface mostra indicador de digitação e aviso de demora.
- **SQLite + limitadores em memória:** feitos para um único processo. Para várias instâncias seria necessário banco externo e limitadores compartilhados.
- **Dados por conta ou navegador:** com o login Google, o histórico fica vinculado à conta (tabela `users`) e o cookie `jarvis_client` é vinculado ao cliente estável dela; sem login, fica vinculado ao cookie `jarvis_client` anônimo. Limpar cookies ou trocar de navegador/dispositivo sem login equivale a um novo usuário. No plano gratuito do Render, sem disco persistente, contas e histórico podem se perder em reinícios/deploys.
- **Imagens dependem do provedor:** a chave gratuita do Gemini usada no desenvolvimento não tem cota para modelos de imagem; o app então usa o Pollinations gratuito, com limite de 1 imagem a cada 45 s por rede, até 768x768 e possível marca d'água. Geração sem essas restrições exige habilitar cota no Gemini ou configurar outro provedor de imagem.
- **Vídeos dependem da cota gratuita do CLōD:** com a chave do servidor (`CLOD_API_KEY`), são 3 vídeos de 5 s por dia em todo o servidor (cota da conta CLōD, renovada à meia-noite UTC); ao esgotar, a interface explica e não cobra nada. Quem conectar a própria conta CLōD tem 3 vídeos grátis por dia separados (no usuário CLōD dele, 3/dia por usuário CLōD — gerar outra chave na mesma conta não renova a cota e entrar com o mesmo e-mail/Google continua sendo o mesmo usuário), sem consumir a cota do servidor. O modelo gratuito entrega 720p com áudio e leva cerca de 1 minuto por vídeo. Sem `CLOD_API_KEY`, a seção continua disponível apenas para quem conectar a própria conta CLōD (se `CLOD_BASE_URL` e `CLOD_VIDEO_MODEL` estiverem definidos). No plano gratuito do Render, vídeos salvos em `data/videos/`, quadros em `data/video_frames/` e a contagem diária local são perdidos em reinícios/deploys; a chave CLōD do usuário fica salva no navegador (não no servidor).
- **História em vídeos fica no navegador:** a continuidade (título, cenas concluídas, última descrição e último quadro) é salva no `localStorage` deste navegador, não em um banco durável no servidor — é o que permite continuar no dia seguinte mesmo com o disco efêmero do Render Free. Limpar os dados do navegador, usar outro dispositivo ou outro navegador não mostra a história; a qualidade da continuação visual depende do image-to-video do LTX 2.5 e, se o quadro não puder ser extraído, a cena continua apenas pelo texto.
- **Voz depende do navegador:** qualidade, vozes e disponibilidade de reconhecimento variam entre Chrome, Edge, Safari e Firefox/dispositivo.
- **Análise de imagens depende de provedor com visão:** usa o modelo de chat configurado (Gemini ou compatível com visão). A qualidade segue o modelo; no plano gratuito do Gemini, a cota de visão é a mesma do chat. Imagens enviadas ficam no disco efêmero do Render e são apagadas em reinícios/deploys e após 3 dias; o histórico reenvia só as 2 imagens mais recentes.
- **Sem busca na internet:** o modelo responde apenas com o conhecimento dele e o histórico da conversa.
- **E-mail depende do SMTP:** sem configuração válida, os tickets ficam só no banco local.

---

## English overview

**JARVIS AI — Created by Daniel** is an open-source, full-stack AI assistant built with **Python, FastAPI, SQLite, and vanilla HTML/CSS/JavaScript**. It ships with:

- **Markdown chat** with conversation history, per-browser isolation, copy button, text-to-speech and retry on failure.
- **Real multimodal image understanding:** attach a PNG/JPG/WEBP image (up to 5 MB) via the paperclip or `Ctrl+V`; the image is sent to Gemini (or any vision-capable OpenAI-compatible provider) and the two most recent images stay in the conversation context. Uploads are private to the browser that sent them and expire after 3 days.
- **Real image generation** through Gemini or OpenAI-compatible image models, with automatic fallback to the free Pollinations endpoint (no simulated results).
- **Free short videos (5 s with audio):** the Videos studio uses the free LTX 2.5 model on CLōD (`clod/ltx-2p5`) with a server-side atomic daily cap of **3 free videos per day** shared across the whole site (renews at 00:00 UTC), background processing with live progress, HTML5 player, gallery, download and delete. Failed generations and videos interrupted by a server restart return the daily slot (each reservation is linked to its video via `videos.request_id`); MP4 bytes are validated and stored on the server, served only to their owner.
- **Own CLōD account (optional, per user):** each person can connect their own free CLōD account in the Videos section (sign in at `app.clod.io/auth`, create a key at `app.clod.io/user/api-keys`, paste it in JARVIS) to get their own **3 free videos per day** on their CLōD account, separate from the server's shared quota and without consuming it. The key lives only in the browser's `localStorage` (scoped by Google account or guest), is validated once through `POST /api/videos/clod/validate` without spending quota, is sent only in the `X-Clod-Key` header of `POST /api/videos`, and is used by the backend in memory for that video only — the key itself is never written to the database, files or logs (only a keyed HMAC-SHA256 fingerprint is stored in `api_requests.scope` to count the per-key daily cap). If CLōD rejects the key (401/403) the video fails with `error.code="auth"` and a specific message, with no fallback to the server key and without marking the server service as degraded; the UI opens the form to connect another key. Videos generated with the user's key are counted under a separate `video_own` daily quota (3/day per key, no global cap), and they still work when `CLOD_API_KEY` is not configured on the server (`video.own_key_supported`); `/api/status` exposes `own_today`/`own_remaining` only as aggregate usage of that browser, and the UI no longer blocks generation on them. The free allowance is per CLōD user (3 free videos/day per CLōD user, i.e. per login): connecting the same account used by the server does not add extra quota, creating a new key in the same CLōD account does not renew it, and signing in with the same email/Google account is still the same CLōD user — a new key starts a fresh local per-key counter and the request reaches CLōD, which enforces the user limit. When the user's daily free videos are used up (the real CLōD API answers `402 insufficient_quota` with "Your free videos for today are used up" or another free-video-limit wording such as "Free video limit reached", "Daily free video allowance exhausted" or "Out of free videos", or `429 free_requests_exhausted`), JARVIS fails the video with `error.code="free_exhausted"`, a clear per-user daily-limit message with the midnight UTC reset (and, for an own key, guidance to use another CLōD account with a different email/login or add credits at `app.clod.io`), and refunds the slot; the UI marks the connected account as exhausted until midnight UTC (persisted per account in `localStorage` as `jarvis.clodExhausted.v2:<account>`, cleared by connecting/switching/disconnecting the key; the legacy `v1` marker written by the previous version on any quota error is ignored and removed when loading the connection), disables generation and explains that the quota belongs to the CLōD user. Other quota errors on the user's own key (`budget_exceeded`, `apikey_budget_exceeded`, `project_budget_exceeded`, balance-related `insufficient_quota`, `free_allowance_unavailable`, `human_check_required`) keep `error.code="quota"` and do not mark the account as exhausted for the day; when `402 insufficient_quota` arrives without the free-video wording, the own-key message covers both cases (no credits or today's free videos already used), tells the user to use another CLōD account (different email/login) or add credits at `app.clod.io`, and appends the sanitized original CLōD detail (never the key), keeping the generate button available. `free_allowance_unavailable`, `human_check_required` and "free capacity" (`model_at_capacity`) are not treated as an exhausted daily free quota. Permission/budget errors on the user's own key (`insufficient_scope`, `model_not_allowed`, `ip_not_allowed`, `budget_exceeded`, etc.) also have specific Portuguese messages. When connecting a key (`POST /api/videos/clod/validate`), invalid keys (401) return `400 clod_key_rejected`, while keys that authenticate but are restricted (403/402: read-only/billing preset, blocked IP, sandbox/zero or exhausted budget, missing team, etc.) return `400 clod_key_restricted` with the specific reason instead of the generic copy-the-full-key warning; an exhausted daily free quota (402/429) does not block connecting. Likewise, when CLōD refuses the server account's daily free quota, the backend remembers the UTC day in memory (`/api/status` → `video.server_exhausted_today=true`), answers `429 free_exhausted` without calling CLōD again until midnight UTC (own keys keep working), and the UI persists the same per-account marker (`jarvis.serverVideoExhausted.v1:<account>`) so the quota panel does not show “3 de 3 restante(s)” again after Render restarts its ephemeral SQLite.
- **Video stories across days:** each video is a scene of a story. The next day (after the free quota renews) users can **continue the story** — the next scene is sent to LTX 2.5 as image-to-video using the previous scene's last frame (extracted server-side with ffmpeg via `imageio-ffmpeg`) plus its description — or **start from scratch** (a new story replaces the current one only when its first scene succeeds). Story state and the last frame live in the browser's `localStorage`, so they survive page reloads, Render Free spin-downs and the daily quota reset; failed generations keep the current story intact.
- **Multi-provider routing** across Google Gemini, OpenAI, Groq, OpenRouter, DeepSeek and custom endpoints, with priority, single retry on transient errors, cooldowns and an explicit quota-exhausted message.
- **Browser voice** using the Web Speech API for dictation and read-aloud, with no API cost.
- **Google sign-in (OAuth 2.0 / OpenID Connect):** "Entrar com Google" button, authorization code flow with PKCE and signed state cookie, backend-only token exchange using the basic `openid email profile` scopes, a `users` table for automatic account creation, the app's own signed session cookie and a privacy policy at `/privacidade`. Can be required (`JARVIS_REQUIRE_GOOGLE_LOGIN=true`) or optional alongside open access / access code.
- **Optional Android app (APK):** a signed Trusted Web Activity generated with the official Bubblewrap tool, published at `/app` and `/download/android` (package `com.daniel.jarvisai`, version 1.0.0, Android 7.0+, no dangerous permissions). It opens the live site full-screen in Chrome with the same account and history, updated automatically whenever the site is updated; Asset Links, PWA manifest, icons and the SHA-256 of the APK are served by the app itself.
- **Security and limits:** signed `HttpOnly` cookies, Google sign-in, optional access code or public open access, per-minute and daily limits, concurrency caps, magic-byte upload validation, restrictive CSP and no secrets in the frontend or logs.
- **Free-tier deployment:** Dockerfile + `render.yaml` blueprint, plus an offline pytest suite with 134 tests and GitHub Actions CI.

**Live demo (free Render tier — may take 30–60 s to wake up):** https://jarvis-ai-q8vm.onrender.com

**Run locally:** install Python 3.11+, copy `.env.example` to `.env`, set `GEMINI_API_KEY`, then:

```bash
pip install -r requirements-dev.txt
python run.py
```

**Tests:** `python -m pytest -q` (offline; 2 optional live tests are skipped by default).

**Docs and contributing:** the full documentation below is in Portuguese. See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) for community expectations and [SECURITY.md](SECURITY.md) for reporting vulnerabilities. Licensed under the [MIT License](LICENSE).

---

## 15. Créditos

**JARVIS AI — Criado por Daniel.** Interface inspirada no estilo visual do projeto `elite-motors` (preto, vermelho e branco; fontes Syne, Manrope e JetBrains Mono locais).

Dependências principais: FastAPI, Uvicorn, google-genai, openai, httpx, python-dotenv, imageio-ffmpeg (ffmpeg estático para extrair o último quadro das histórias em vídeo), pytest.

---

## 16. Licença

Distribuído sob a licença **MIT** — veja [LICENSE](LICENSE). Você pode usar, copiar, modificar e distribuir, inclusive comercialmente, mantendo o aviso de copyright.
