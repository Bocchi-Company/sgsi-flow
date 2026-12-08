# Instruções para Codex — Repositório SGSI Flow

## Missão
Evoluir incrementalmente o MVP SGSI Flow para uma plataforma de implementação e gestão da ISO/IEC 27001:2022, conforme o material original recebido do cliente. Prioridade: segurança/isolamento de organizações, facilidade de uso e rastreabilidade de evidências/documentos.

## Leia antes de programar
- `README.md` para instalação e advertências.
- `docs/RASTREABILIDADE.md` para fontes e mapeamento.
- `app/data/catalog.json` e `app/data/documents.json` para os itens e modelos existentes.
- `app/assets/cronograma_original.xlsx` e `app/assets/toolkit.zip` como fontes imutáveis.
- `../../PROMPT_INICIAL_PARA_CODEX.md` e `../../documentacao/` no pacote de entrega, quando disponíveis.

## Regras obrigatórias
- Não alterar ou apagar os dois arquivos originais em `app/assets/`.
- Não inventar cláusulas, controles, evidências, justificativas ou conteúdo de política da empresa.
- Toda consulta ou operação sobre dados de clientes deve restringir por `org_id` e validar papel do usuário.
- Novas rotas mutáveis devem ter CSRF/autorização e testes de acesso negativo.
- Nunca expor evidências/documentos em `/static` ou endereços públicos.
- Documentos são **minutas**. Aprovação administrativa local não equivale a assinatura eletrônica nem certificação.
- Preservar arquivos DOCX originais, placeholders e rastreabilidade do modelo. Marcar campos sem fonte e pedir revisão humana.
- Não gerar/reter segredos no repositório. `.env`, bancos reais, uploads e backups devem continuar fora do versionamento.
- Evitar refatorações amplas quando uma mudança incremental alcançar o mesmo resultado.
- UI e documentação para o cliente em português brasileiro, com instruções claras e acessibilidade.
- Separar claramente estado implementado, planejamento e requerimentos de produção.

## Padrão de trabalho
1. Rodar `pytest -q` antes das mudanças e registrar resultado.
2. Explicar qual requisito funcional está sendo implementado e quais fontes suportam a decisão.
3. Implementar o menor incremento que tenha ponta a ponta e testes úteis.
4. Rodar testes, revisar segurança multi-tenant, atualizar README/changelog.
5. Relatar os limites e débitos técnicos sem alegar que a ISO foi cumprida automaticamente.

## Stack atual
FastAPI + Jinja2, Python 3.12+, SQLite, `python-docx`, Docker Compose, HTML/CSS/JS. Para piloto, preservar execução local; considerar PostgreSQL/RLS, object storage privado, MFA e serviços adicionais apenas com plano incremental e testes.
