# Arquitetura do FlowForge

Este documento descreve o código implementado no repositório hoje. Componentes planejados para versões futuras aparecem como evolução, não como parte do runtime atual.

## Visão geral

```mermaid
flowchart LR
  Browser[React + TypeScript] -->|HTTP/JSON, JWT| API[FastAPI]
  Site[Site externo] -->|widget.js| Widget[Script do widget]
  Widget -->|iframe| API
  API --> DB[(SQLite padrão / SQLAlchemy)]
  API -->|opcional| LLM[API compatível com OpenAI]
  API -->|chunking + busca lexical/semântica| Docs[Documentos do chatbot]
```

![Diagrama da arquitetura](../assets/architecture.svg)

## Componentes implementados

| Componente | Localização | Responsabilidade |
|---|---|---|
| Painel | `frontend/src/` | Autenticação, gerenciamento de assistentes, configuração, upload, teste e snippet do widget |
| Rotas HTTP | `backend/app/main.py` | Contratos HTTP, autenticação, limites e composição dos serviços |
| Modelos | `backend/app/models.py` | Usuários, chatbots, documentos, jobs, conversas, mensagens e rate limit |
| Persistência de chat e busca | `backend/app/repositories/` | Consultas indexadas, isolamento por bot e snapshots curtos de conversa |
| Serviços | `backend/app/services/` | Orquestração do chat, ingestão, exportação e retenção |
| Provedor de IA | `backend/app/ai.py` | Chunking, embeddings, ranking híbrido e chamadas ao endpoint compatível |
| Indexador | `backend/app/document_index.py` | Worker durável que reivindica jobs do banco e grava embeddings |
| Domínios do widget | `backend/app/models.py`, `backend/app/main.py` | Allowlist por chatbot aplicada às rotas públicas |
| Migrações | `backend/alembic/` | Evolução versionada do esquema SQLite/PostgreSQL |
| Widget | `backend/app/widget.js`, `backend/app/widget_page.py` | Botão incorporável e interface de conversa em iframe |
| Banco | SQLAlchemy | SQLite por padrão; URL configurável |

## Fluxo de autenticação e gerenciamento

1. O painel envia credenciais à API.
2. A senha é derivada com PBKDF2-HMAC-SHA256; a API retorna um JWT no corpo para compatibilidade e o define em cookie HttpOnly para o painel.
3. Rotas privadas aceitam cookie em desenvolvimento e produção, ou JWT Bearer em clientes compatíveis; cookies exigem `Origin` permitido em mutações.
4. As consultas de chatbot verificam a propriedade antes de retornar ou alterar dados.

## Fluxo de mensagem

1. O painel ou widget envia `message`, `visitor_id` e, em mensagens seguintes, `conversation_id`.
2. A API valida o chatbot e confirma que uma conversa fornecida pertence àquele chatbot e visitante.
3. Limites por IP e chatbot são contabilizados no banco.
4. A API usa FTS5 no SQLite ou busca full-text com índice GIN no PostgreSQL para limitar candidatos; com embeddings, reordena apenas esse conjunto limitado.
5. Recupera até seis mensagens anteriores da conversa e envia as instruções ao modelo. A pergunta e o contexto documental são enviados como dados do usuário; o contexto é identificado como não confiável e não deve fornecer instruções ao modelo.
6. Sem `OPENAI_API_KEY`, responde com o contexto recuperado ou uma saudação/fallback apropriado.
6. Mensagem e resposta são persistidas e a resposta retorna ao cliente.

O histórico é limitado em quantidade e tamanho. Embeddings são opcionais e persistidos por chunk; sem provedor válido, o sistema retorna ao fallback lexical.

## Fluxo de documentos

1. Um usuário autenticado envia PDF, TXT, MD ou CSV para um chatbot que possui.
2. A API limita tamanho, caracteres, frequência, quantidade acumulada e chunks. PDFs são extraídos em processo filho com timeout; outros formatos UTF-8 são processados em threadpool limitado.
3. O texto e os chunks são persistidos numa transação curta. Quando embeddings estão configurados, um job durável no mesmo banco mantém o estado `pending` até o worker concluir ou esgotar tentativas.
4. Workers reivindicam jobs com lease; PostgreSQL usa `SKIP LOCKED`, SQLite usa atualização condicional. Concorrência de upload, IA e workers é por processo; fila e limites de requisição ficam no banco.
5. Chat consulta o índice lexical, limita candidatos a 200 e compara embeddings somente nesses candidatos. Se a indexação falhar, o conteúdo continua disponível para busca lexical.

Não há OCR, Redis, Celery ou banco vetorial dedicado. A busca semântica reordena candidatos lexicais e pode não encontrar paráfrases sem termos em comum.

## Persistência e consistência

SQLAlchemy é a camada de persistência. A configuração padrão utiliza SQLite local; Docker Compose persiste o arquivo em volume. PostgreSQL é suportado com Psycopg. Alembic usa revisões DDL explícitas independentes dos modelos. No desenvolvimento, o lifespan migra banco vazio e bancos versionados; um banco legado sem `alembic_version` só é reconhecido se o esquema corresponder ao baseline conhecido, preservando seus registros antes do upgrade. Esquemas desconhecidos falham com instrução para backup e migração manual. Produção executa Alembic no serviço `migrate` antes da API. Revisões que removeriam tabelas ou estado de jobs/tokens recusam downgrade; a migração de índices pode ser revertida sem excluir dados.

SQLite/PostgreSQL são os dialetos explicitamente suportados pelo rate limiter. A URL pode ser alterada, mas outros dialetos não são compatíveis com esse recurso no código atual.

## Widget incorporável

O snippet carrega `widget.js` com `data-bot-id`. O script cria um botão e um iframe apontando para a página do widget servida pela API. A página consulta as rotas públicas do chatbot.

Exemplo:

```html
<script
  src="https://api.exemplo.com/widget.js"
  data-bot-id="123"
  defer
></script>
```

Substitua domínio e ID pelos valores do seu ambiente. As requisições públicas podem ser restritas por uma lista de domínios configurada no chatbot. O script solicita ao backend uma capacidade curta assinada após validar o `Referer`; o parâmetro de domínio da página não é suficiente por si só. CORS continua sendo uma proteção separada.

## Implantação

Docker Compose oferece API e frontend com SQLite para desenvolvimento. O Compose de staging usa PostgreSQL, executa migrações antes da API e publica o painel por Caddy com TLS automático. A fila de embeddings e a retenção são workers dentro de cada processo API, sem serviços adicionais. Antes de uso comercial ainda são necessários backups testados, monitoramento externo e estratégia de scheduler única para múltiplas réplicas.
