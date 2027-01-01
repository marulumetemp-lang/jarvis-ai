# Política de segurança

O JARVIS AI é um projeto open source mantido por Daniel. Levamos a segurança a sério: o app lida com chaves de API, cookies de sessão, uploads de imagens e dados de conversas.

## Versões suportadas

Apenas a branch `main` (último commit publicado) recebe correções de segurança.

## Como reportar uma vulnerabilidade

**Não abra uma issue pública com detalhes exploráveis, chaves, tokens ou dados pessoais.**

1. Prefira o recurso **Private vulnerability reporting** do GitHub: aba **Security → Report a vulnerability** no repositório.
2. Se o recurso não estiver disponível, abra uma issue curta apenas dizendo que deseja reportar um problema de segurança e peça um canal privado, sem detalhes técnicos.

Inclua, se possível:

- descrição do problema e impacto;
- passos para reproduzir (ou prova de conceito mínima);
- versão/commit afetado e ambiente (navegador, sistema, deploy local ou Render);
- sugestão de correção, se tiver.

Não inclua segredos reais no relato; use valores de exemplo.

## Escopo

Estão no escopo, entre outros:

- vazamento de chaves de API, cookies de sessão ou dados entre navegadores;
- bypass de autenticação/código de acesso, de limites de taxa ou de isolamento por `jarvis_client`;
- upload de arquivos maliciosos, path traversal, execução remota de código, XSS/CSRF;
- exposição indevida de conversas, imagens geradas ou uploads de outro usuário;
- falhas de configuração que exponham o `.env` ou a documentação interna.

Fora do escopo: ataques de negação de serviço volumétricos contra o Render ou provedores de terceiros, engenharia social e relatos automatizados sem impacto real.

## Boas práticas para quem forja ou usa uma instância

- Nunca faça commit do `.env`; cadastre as variáveis no painel da plataforma.
- Use `JARVIS_SECRET_KEY` forte e fixa (64 caracteres hexadecimais).
- Sirva sempre por HTTPS (cookies `Secure` e microfone dependem disso).
- Restrinja `FORWARDED_ALLOW_IPS` ao proxy confiável quando usar `PROXY_HEADERS=1`.
- Mantenha as dependências atualizadas e revise os limites de uso antes de expor o site publicamente.

Responderemos o mais rápido possível, em caráter de melhor esforço, sem prazo garantido. Obrigado por ajudar a manter o projeto seguro!
