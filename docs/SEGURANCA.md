# Segurança e privacidade

Este documento registra controles encontrados no MVP e lacunas conhecidas. Não representa certificação, auditoria independente ou garantia de adequação legal.

## Controles implementados

- Senhas derivadas com PBKDF2-HMAC-SHA256 e comparação resistente a timing.
- Tokens JWT assinados com algoritmo HS256 e prazo de expiração.
- Rotas privadas verificam usuário autenticado; operações de chatbot restringem por proprietário.
- Upload restringe formatos, tamanho e conteúdo textual vazio.
- Upload aplica limites de frequência, quantidade acumulada e chunks; a extração roda fora do event loop com concorrência limitada.
- Limites para autenticação por IP, chat por IP e chat por chatbot, armazenados no banco.
- Inicialização em produção rejeita a chave padrão/exemplo e CORS wildcard.
- Chave do provedor de IA lida no backend, não enviada como dado do painel/widget.
- Conta autenticada pode exportar seus dados e solicitar exclusão integral.
- Conversas podem ser removidas por uma limpeza de retenção configurável via `RETENTION_DAYS`.
- Mutações autenticadas pelo cookie exigem cabeçalho `Origin` presente em `CORS_ORIGINS`; clientes Bearer continuam compatíveis.
- Tokens incluem versão por conta; redefinir senha invalida tokens anteriores.
- Links novos de redefinição de senha também carregam essa versão e só podem ser usados uma vez; links emitidos antes da migração continuam aceitos até expirar.
- SQLite ativa chaves estrangeiras por conexão para aplicar exclusão em cascata.
- Indexação de embeddings usa jobs persistidos, lease e tentativas limitadas; falha do provedor mantém a busca lexical disponível.

## Configuração segura

1. Use `APP_ENV=production`.
2. Gere `SECRET_KEY` aleatória, exclusiva, com pelo menos 32 caracteres; armazene-a em secret manager.
3. Configure `CORS_ORIGINS` somente com origens necessárias. CORS não substitui autenticação nem validação de origem do widget.
4. Use HTTPS no proxy/ingress; encaminhe IP real somente por proxies explicitamente confiáveis.
5. Proteja o arquivo de banco e seus backups; defina retenção, acesso e criptografia adequados ao ambiente.
6. Não registre tokens, chaves, mensagens ou conteúdo documental sem necessidade definida.
7. Monitore limites e gastos do provedor: a cota atual conta mensagens, não valor monetário.

## Lacunas e riscos conhecidos

- A allowlist por chatbot é aplicada às rotas públicas por capacidade curta assinada pelo backend. É necessário configurar os domínios autorizados no assistente.
- A allowlist de domínio não é autenticação forte: cabeçalhos HTTP podem ser falsificados por clientes externos. Ela não substitui autenticação, autorização de visitantes ou regras de abuso.
- `visitor_id` identifica a conversa, mas não é uma credencial forte; não deve ser tratado como autenticação.
- Não há MFA. Recuperação de senha, verificação de e-mail e exclusão existem, mas envio de e-mail exige SMTP configurado.
- Consentimento do visitante e aviso de privacidade comercial ainda devem ser implementados pelo operador.
- Documentos são enviados ao modelo como contexto não confiável, fora do papel `system`; isso reduz prompt injection, mas não garante que o modelo ignore todo conteúdo malicioso.
- Extração de PDF não é sandbox de sistema operacional. O Compose de staging limita recursos do container e a concorrência por processo; mantenha limites de CPU/memória e bibliotecas revisados.
- Rate limit usa janela fixa e banco; não substitui proteção de borda, monitoramento ou mitigação distribuída.
- O frontend não grava mais o JWT no `localStorage`; sessões de painel usam cookie `HttpOnly`.
- A autenticação Bearer continua aceita por compatibilidade durante a migração.
- Login e cadastro também definem um cookie `flowforge_access` com `HttpOnly` e `SameSite=Lax`; em produção o cookie é `Secure`.
- Rate limits, fila de jobs e retenção usam o banco compartilhado; semáforos e cache de embeddings continuam locais a cada processo.
- O worker de retenção inicia em cada processo API de produção. Em múltiplas réplicas, a mesma limpeza idempotente pode rodar em paralelo; implantações maiores devem eleger scheduler único.
- SQLite e migrações automáticas de desenvolvimento não fornecem, por si sós, alta disponibilidade ou operação concorrente de produção.

## Privacidade e LGPD

Antes de uso comercial, definir finalidade e base legal, aviso de privacidade para operadores e visitantes, retenção, exclusão, atendimento a direitos dos titulares, suboperadores (incluindo provedor de IA), transferências internacionais e resposta a incidentes com assessoria adequada.

## Relato de vulnerabilidades

Não publique dados pessoais, segredos nem detalhes exploráveis em issues públicas. Contate os mantenedores por canal privado do repositório, com passos de reprodução seguros e impacto observado.
