# Guia do usuário

Este guia acompanha a interface atualmente implementada. Os nomes de botões podem mudar conforme o painel evolui.

## 1. Criar uma conta

1. Abra o painel.
2. Escolha **Cadastre-se**.
3. Informe um e-mail válido e uma senha de pelo menos 8 caracteres.
4. Entre com as mesmas credenciais.

No desenvolvimento local, a API precisa estar ativa em `http://localhost:8000` junto com o frontend em `http://localhost:5173`.

## 2. Criar e configurar um assistente

1. Na visão geral, escolha **Criar assistente**.
2. Informe um nome e confirme.
3. Em **Configuração**, preencha empresa, descrição, instruções e mensagem de boas-vindas; escolha uma cor.
4. Aguarde o indicador de salvamento. As alterações são persistidas pela API.

Instruções claras e informações atuais ajudam o assistente, mas não garantem respostas corretas.

## 3. Adicionar documentos

1. Abra **Base de conhecimento**.
2. Selecione PDF, TXT, MD ou CSV de até 5 MB.
3. Aguarde a confirmação. O texto extraído fica disponível à busca lexical; com `OPENAI_API_KEY`, embeddings são indexados em segundo plano.
4. Consulte nome, quantidade de caracteres, data e estado da indexação dos arquivos carregados. `Indexando…` indica um job pendente; `Indexação falhou` mantém busca lexical ativa.
5. Use **Excluir** ao lado de um documento para removê-lo da base.

O texto extraído também tem limite de 500.000 caracteres por documento. Arquivos acima de qualquer limite são rejeitados integralmente. PDFs digitalizados sem camada de texto e arquivos vazios não são aceitos; falhas de extração são mostradas como erro. Evite enviar informações pessoais ou confidenciais sem revisar as políticas do seu ambiente.

## 4. Testar

1. Abra **Testar assistente**.
2. Envie perguntas que representem situações reais.
3. Teste perguntas sem resposta na base para avaliar como o assistente lida com falta de informação.
4. Use **Limpar conversa** para iniciar outra conversa de teste.

Sem `OPENAI_API_KEY`, o chat retorna trechos encontrados ou informa que não há informação suficiente. Com chave, o backend consulta o modelo configurado.

## 5. Publicar

1. Abra **Publicar** e copie o snippet exibido.
2. Substitua o host da API pela URL HTTPS pública do seu ambiente, caso necessário.
3. Adicione o script ao HTML do site.
4. Teste o widget em uma página de homologação antes de publicar amplamente.
5. Em **Configuração**, informe os domínios autorizados, como `https://seudominio.com`.
6. Confira o checklist de publicação antes de distribuir o snippet.

Domínios não autorizados não recebem uma capacidade válida do widget. Ainda assim, mantenha HTTPS e controles de segurança adicionais em produção. Essa proteção limita embedding em sites não autorizados, mas não identifica ou autentica visitantes individuais.

## 6. Excluir

Use **Excluir** no assistente e confirme. O backend exclui o chatbot e dados associados por cascata. Exportação de dados e exclusão de conta estão disponíveis pela API autenticada, mas ainda não possuem controles no painel.

## Problemas comuns

| Sintoma | Verificação |
|---|---|
| Cadastro não responde | Confirme que API e painel estão ativos; veja a aba Network/console do navegador |
| Erro de CORS | Confira `CORS_ORIGINS` e a origem exata do painel |
| Chat indisponível | Confira conectividade/configuração do provedor e limites de requisição |
| Documento rejeitado | Verifique formato, limite de 5 MB, limite de caracteres e se há texto UTF-8 extraível |
