# Changelog

Todas as mudanças relevantes deste projeto são registradas aqui. O formato segue, de forma resumida, [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o projeto usa [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

### Alterado

- **Formulário de suporte sem SMTP:** a resposta da API não expõe mais nomes de variáveis técnicas ao visitante; a interface informa que o envio automático de e-mail não está ativo e oferece um link para abrir uma issue no GitHub (canal público de suporte).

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
