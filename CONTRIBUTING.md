# Contribuindo com o JARVIS AI

Obrigado pelo interesse em ajudar! Este projeto é um assistente de IA completo, com backend em Python/FastAPI, frontend em HTML/CSS/JS puro e foco em funcionar de verdade — sem respostas simuladas, sem segredos no repositório e sem quebrar o deploy gratuito do Render.

Contribuições em português ou inglês são bem-vindas. Ao participar (issues, pull requests, comentários ou qualquer outro canal do projeto), você concorda em seguir o [Código de Conduta](CODE_OF_CONDUCT.md).

## Formas de contribuir

- **Reportar bugs:** use o modelo de issue de bug, informando passos para reproduzir, comportamento esperado e navegador/sistema.
- **Sugerir melhorias:** abra uma issue de funcionalidade explicando o problema que ela resolve.
- **Enviar código:** correções de bugs, novos testes, melhorias de acessibilidade, documentação e novas integrações de provedores são muito bem-vindas.
- **Melhorar a documentação:** erros de digitação, exemplos de deploy e traduções ajudam bastante.

Para mudanças maiores (nova arquitetura, novo provedor, mudança de contrato da API), abra uma issue antes de investir muito tempo, para alinharmos o desenho.

## Ambiente de desenvolvimento

Requisitos: Python 3.11 ou superior (testado em Python 3.14) e um navegador moderno.

```powershell
# na raiz do repositório
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
# edite o .env e preencha GEMINI_API_KEY (nunca faça commit dele)
python run.py
```

Abra `http://127.0.0.1:8000`. O `.env.example` já vem com `JARVIS_OPEN_ACCESS=true` (acesso público local).

## Testes

Os testes comuns não acessam a internet nem gastam cota de provedor:

```powershell
$env:PYTHONIOENCODING = "utf-8"
python -m pytest -q
```

Os testes ao vivo são opcionais e usam a chave real do `.env`:

```powershell
$env:RUN_LIVE_TESTS = "1"
python -m pytest -q tests/test_live.py
```

Regras para pull requests:

1. **Todo bug corrigido ou funcionalidade nova deve vir com teste** em `tests/`, usando os provedores falsos de `tests/conftest.py`.
2. **Nenhum teste comum pode depender de rede**, de chaves reais ou de tempo real (respeite os limites de taxa em memória e use mocks/fakes).
3. **Rode a suíte completa** antes de abrir o PR: `python -m pytest -q`.
4. **Não inclua segredos**, `.env`, bancos `data/*.db`, imagens geradas/uploads nem capturas com dados pessoais.
5. **Mantenha o escopo focado:** um PR por assunto, com descrição curta do problema e da solução.
6. **Siga o estilo existente:** Python tipado e modular em `app/`, JavaScript puro em `static/js/app.js`, textos da interface em português e acessibilidade preservada (rótulos ARIA, foco visível, contraste).
7. **Segurança em primeiro lugar:** valide entradas com Pydantic, não exponha chaves em respostas/logs/frontend, mantenha o isolamento por cookie `jarvis_client`, os limites de taxa e a CSP restritiva. Mudanças de segurança devem atualizar `README.md` e `tests/`.

O CI (`.github/workflows/ci.yml`) roda a mesma suíte em Python 3.12 a cada push e pull request para `main`.

## Ideias para começar

- Streaming de respostas (SSE) com indicador de digitação progressivo.
- Testes de integração para o fluxo completo de upload + visão + histórico.
- Novos provedores compatíveis com visão (ex.: exemplos de configuração para OpenRouter/Groq).
- Melhorias de acessibilidade e navegação por teclado na interface.
- Tradução da interface para inglês/espanhol (mantendo o português como padrão).
- Persistência de limites de taxa e suporte a múltiplos workers (hoje o SQLite e os limitadores são de processo único).
- Build e verificação automatizada da imagem Docker no CI.

## Licença

Ao contribuir, você concorda que sua contribuição será distribuída sob a licença **MIT** deste repositório (veja [LICENSE](LICENSE)).
