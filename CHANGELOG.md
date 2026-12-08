# Changelog

## 0.2.0

- Questionário de requisitos e controles com etapas para resposta, evidências e revisão. Rascunho persistente por cliente e item, retomada pelo catálogo e verificação de alterações simultâneas antes de sobrescrever ou confirmar.
- Revisão guiada com pendências de aplicabilidade, justificativa, descrição e evidência. A confirmação atualiza a avaliação registrada em uma transação.
- Evidências com autoria, data, SHA-256 e auditoria de download. A última evidência de um item aplicável concluído pode ser removida depois de anexar uma substituta ou atualizar a situação do item.
- Minutas Word com origem dos campos, substituições manuais e campos pendentes. A inclusão de respostas registradas no anexo é opcional. Os dois arquivos originais e os catálogos permanecem com os mesmos hashes.
- Migração SQLite 1 e testes de recuperação de rascunho, isolamento, permissões e preservação dos dados da versão anterior.

### Prioridades de evolução

| Prioridade | Trabalho pendente | Dependência |
| --- | --- | --- |
| P0 · Segurança e correção | Ampliar a matriz de autorização e auditoria, fortalecer autenticação e sessões, avaliar formatos de arquivo e varredura antimalware e testar restauração de backups. | Planos de acesso e retenção, ambiente de restauração, critérios de segurança para piloto. |
| P1 · Fluxo guiado | Assistente de perfil da organização e fila de pendências por responsável. | Modelo de escopo, responsáveis, unidades e ativos. |
| P2 · Governança | Revisão e versões de documentos e evidências, aprovações técnicas e vínculos formais entre riscos, controles e evidências. | Papéis de revisão, metodologia de risco, política de retenção e revisão dos mapeamentos do toolkit. |
| P3 · Operação SaaS | PostgreSQL com isolamento reforçado, armazenamento privado de objetos, monitoração e integrações. | P0 validado, estratégia testada de migração e restauração, infraestrutura e requisitos de privacidade. |
