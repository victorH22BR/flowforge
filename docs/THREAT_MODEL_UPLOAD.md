# Threat model: upload e processamento de documentos

## Entradas não confiáveis

- Nome e conteúdo de arquivos enviados por usuários autenticados.
- PDF, TXT, MD e CSV podem conter texto malicioso, metadados ou instruções de prompt.
- Consultas públicas e `visitor_id` podem ser usados para criar ou continuar conversas.

## Ativos protegidos

- Conteúdo documental e conversas.
- Credenciais, JWT/cookies e segredo de assinatura.
- Memória, CPU e armazenamento do processo da API.
- Disponibilidade e integridade do banco.

## Controles existentes

- Autenticação e propriedade do chatbot nas rotas privadas.
- Allowlist de extensões e limites configuráveis de bytes e caracteres.
- Limites acumulados de documentos e caracteres por conta/assistente, limite de uploads por hora e máximo de chunks por arquivo.
- Limite de upload processado antes da persistência.
- Extração de PDF limitada a dois trabalhos simultâneos por processo da API e executada em processos filhos com limite de 12 s de CPU, 384 MiB de memória e timeout externo de 15 s.
- Embeddings enviados em lotes limitados após limitar a quantidade de chunks por arquivo.
- Texto vazio ou inválido é rejeitado.
- Rate limits persistidos por IP, chatbot, capability, conta e upload.

## Riscos

| Risco | Impacto | Mitigação atual | Próximo controle |
|---|---|---|---|
| PDF ZIP bomb ou arquivo complexo | CPU/memória alta | Limite de bytes/caracteres, processo filho com limite de CPU/memória e timeout | Sandbox de sistema operacional e monitoramento |
| Upload concorrente | Esgotamento de recursos | Limites por arquivo, conta, assistente, frequência e concorrência de extração | Worker isolado e monitoramento de recursos |
| Prompt injection em documento | Conteúdo usado indevidamente pelo modelo | Contexto enviado como dado JSON não confiável em mensagem de usuário e regra fixa para ignorar comandos documentais | Avaliação adversarial contínua; nenhuma instrução do modelo garante isolamento total |
| Unicode/binário disfarçado | Extração inconsistente | Decodificação UTF-8 estrita em texto | Inspeção de MIME e arquivo |
| Exclusão parcial | Dados residuais | Cascata de banco | Transações e auditoria |
| Falsificação de domínio | Uso externo não previsto | Capability curta assinada | Assinatura robusta e proxy confiável |

## Limites operacionais

- `MAX_DOCUMENT_BYTES`: tamanho bruto máximo.
- `MAX_DOCUMENT_CHARACTERS`: tamanho do texto normalizado.
- `RETENTION_DAYS`: idade máxima para limpeza de conversas.
- O Compose de staging limita a API a 1 CPU e 1 GiB de memória. Operadores devem revisar essas cotas e limites de upload conforme a capacidade do host.

## Responsáveis por incidentes

1. Desabilitar uploads ou o provedor externo.
2. Preservar logs necessários a investigação.
3. Identificar documentos afetados e conversas relacionadas.
4. Revogar capacidades/tokens quando aplicável.
5. Aplicar correção e revisar limites.
