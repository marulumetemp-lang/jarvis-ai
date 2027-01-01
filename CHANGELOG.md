# Changelog

Todas as mudanças relevantes deste projeto são registradas aqui. O formato segue, de forma resumida, [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o projeto usa [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

### Adicionado

- **História em vídeos (continuar no dia seguinte):** cada vídeo gerado passa a ser uma cena de uma história; a caixa **História em andamento** mostra título, cenas concluídas e o último quadro, e deixa escolher **Continuar história (cena N)** ou **Começar do zero**. Na continuação, o navegador envia em `story` o identificador, o título, o número da próxima cena, a descrição da cena anterior e o último quadro (data URI JPEG); o backend valida o quadro, monta o prompt de continuação e o repassa ao CLōD no campo `image` (image-to-video do LTX 2.5). O último quadro de cada MP4 é extraído no servidor com o ffmpeg estático de `imageio-ffmpeg` (nova dependência) para `data/video_frames/` e servido em `GET /api/videos/{id}/frame`; se a extração falhar, a continuação ocorre só pelo texto. A história fica no `localStorage` do navegador (separada por conta Google ou visitante), sobrevive a recargas, ao spin-down do Render Free e à renovação da cota à meia-noite UTC; uma nova história só substitui a atual quando a primeira cena fica pronta, e falhas preservam a história existente. O limite de corpo de `POST /api/videos` sobe para ~585 KB para comportar o quadro, e a exclusão do vídeo apaga também o JPEG do quadro. Metadados `story_id`, `story_title`, `scene_number` e `continued` são acrescentados à tabela `videos` (com migração automática) e às respostas da API; resultado e galeria identificam a cena. Textos da seção, FAQ, README, `.env.example` e política de privacidade atualizados; 10 novos testes offline (total de 104).
- **Geração de vídeos curtos gratuitos (CLōD · LTX 2.5):** nova seção **Vídeos** com clipes reais de 5 segundos com áudio pelo modelo gratuito `clod/ltx-2p5`; até 3 vídeos grátis por dia em todo o servidor (cota reservada de forma atômica no SQLite para nunca passar da conta CLōD, renovada à meia-noite UTC e devolvida se a geração falhar); processamento assíncrono em segundo plano com acompanhamento de progresso e tempo decorrido na interface; download autenticado do MP4 validado por bytes mágicos (`ftyp`) para `data/videos/` e entrega pela própria API com `Range` e `?download=1`; player HTML5, galeria com miniaturas, assistir, baixar, reutilizar descrição e excluir; isolamento por usuário/navegador; mensagens de erro em português mapeadas do CLōD sem vazar detalhes ou a chave; rotas `POST/GET /api/videos`, `GET /api/videos/{id}`, `GET /api/videos/{id}/file` e `DELETE /api/videos/{id}`; `/api/status` informa serviço, modelo, cota e uso de vídeos; variáveis `CLOD_API_KEY`, `CLOD_BASE_URL`, `CLOD_VIDEO_MODEL`, `CLOD_VIDEO_SECONDS`, `DAILY_VIDEO_REQUESTS_*`, `VIDEO_RATE_LIMIT_PER_MINUTE`, `MAX_VIDEO_PROMPT_CHARS`, `VIDEO_TIMEOUT_SECONDS` e `VIDEO_POLL_INTERVAL_SECONDS` documentadas no `.env.example`, `render.yaml` e README (com seção própria sobre cotas e limitações); política de privacidade e FAQ atualizadas; 18 novos testes offline (total de 94).
- **Login e criação de conta com o Google (OAuth 2.0 / OpenID Connect, gratuito):** botão "Entrar com Google" na tela de acesso e no painel de configurações, fluxo *authorization code* com PKCE (S256) e cookie de estado assinado, troca de código e leitura do perfil (`openid email profile`) somente no backend, tabela `users` no SQLite (identificador da conta Google, nome, e-mail, foto, cliente estável e datas), sessão própria `jarvis_session` assinada (14 dias, `HttpOnly`/`SameSite=Lax`/`Secure` em HTTPS), vínculo do cookie `jarvis_client` à conta para manter conversas, imagens e limites, chip da conta no topo com e-mail e botão "Sair" no painel, e mensagens claras para erros do OAuth (`/?auth_error=...`).
- **Modo de acesso `JARVIS_REQUIRE_GOOGLE_LOGIN`:** quando `true`, todas as rotas `/api/*` exigem uma conta Google existente; tem prioridade sobre `JARVIS_OPEN_ACCESS` e `JARVIS_ACCESS_CODE`. Sem credenciais configuradas, o servidor bloqueia com `503 google_not_configured` em vez de liberar acesso. O login com Google também funciona como opção nos modos de acesso público e por código.
- **Página `/privacidade`:** política de privacidade em português explicando o login com Google, cookies essenciais, dados guardados, compartilhamento com provedores de IA, retenção e direitos; links no rodapé da tela de acesso, no painel de configurações e no FAQ.
- **Configuração e documentação:** variáveis `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` e `JARVIS_REQUIRE_GOOGLE_LOGIN` no `.env.example`, `render.yaml`, README (tabela de variáveis, segurança, publicação, checklist, erros comuns e API) e FAQ.
- **Testes:** 13 novos testes offline (total de 76) para o fluxo OAuth com troca de código simulada, PKCE/state, callbacks de erro, modos de acesso, sessão/logout, bloqueio sem credenciais, limite de tentativas, página de privacidade, cache de estáticos, parsing de variáveis e banco.

### Corrigido

- **Cache de celular após deploy:** o HTML agora referencia CSS e JS com versão (`?v=...`) e os arquivos estáticos são servidos com `Cache-Control: no-cache`, evitando que navegadores móveis continuem exibindo a tela antiga de código de acesso depois da atualização para o login com Google.

### Alterado

- **Formulário de suporte sem SMTP:** a resposta da API não expõe mais nomes de variáveis técnicas ao visitante; a interface informa que o envio automático de e-mail não está ativo e oferece um link para abrir uma issue no GitHub (canal público de suporte).
- **Logout e isolamento:** ao sair de uma conta Google, a sessão é apagada e um novo cookie `jarvis_client` anônimo é gerado, evitando que outra pessoa no mesmo navegador veja os dados da conta.
- **FAQ e textos de acesso:** o FAQ explica o login com Google e a página inicial descreve o acesso por conta Google.

## [1.0.0] - 2027-01-01

Primeira versão pública do JARVIS AI.

### Adicionado

- **Chat completo:** respostas em Markdown com código, listas e tabelas; indicador de digitação; botão de copiar; leitura em voz alta; nova tentativa em caso de erro; seletor de modelo.
- **Análise de imagens por visão real:** upload pelo clipe ou colagem com `Ctrl+V` (PNG, JPG e WEBP até 5 MB), envio multimodal real ao Gemini ou a provedores compatíveis com visão, contexto com as duas imagens mais recentes, prévia no balão do usuário e privacidade por navegador.
- **Provedores de IA com fallback:** Google Gemini pelo SDK oficial (`google-genai`) e provedores compatíveis com OpenAI (OpenAI, Groq, OpenRouter, DeepSeek, endpoint personalizado), com prioridade, retry único em erro transitório, cooldown e mensagem exata de cota esgotada.
- **Geração real de imagens:** Gemini ou provedor compatível com OpenAI, validação dos bytes mágicos e fallback gratuito para Pollinations (`flux`), com galeria, download e exclusão.
- **Voz no navegador:** ditado por `SpeechRecognition` e leitura por `speechSynthesis`, com escolha de voz, velocidade ajustável e leitura automática opcional — sem custo de API.
- **Histórico e suporte:** conversas salvas em SQLite por navegador, renomeação e exclusão; FAQ e formulário de suporte com registro de ticket e envio real por SMTP.
- **Acesso público sem senha:** `JARVIS_OPEN_ACCESS=true` libera o site para qualquer pessoa; código de acesso opcional e modo local continuam disponíveis.
- **Segurança e limites:** cookies assinados `HttpOnly`/`SameSite`/`Secure`, isolamento por navegador, limites por minuto e diários, limite de concorrência, validação de corpos e bytes mágicos, CSP restritiva e sanitização de erros.
- **Privacidade dos uploads:** imagens de análise são privadas do navegador que as enviou, removidas após 3 dias e limitadas por orçamento total de armazenamento.
- **Deploy e operação:** `Dockerfile`, `render.yaml` com plano gratuito e health check, `docker-entrypoint.py` com redução de privilégios e configuração via `.env`.
- **Qualidade:** 63 testes automatizados offline (pytest) + 2 testes ao vivo opcionais, workflow de CI no GitHub Actions, documentação detalhada em português, resumo em inglês e capturas de tela.
- **Open source:** licença MIT, guia de contribuição, política de segurança, templates de issue e de pull request.

[1.0.0]: https://github.com/marulumetemp-lang/jarvis-ai/releases/tag/v1.0.0
