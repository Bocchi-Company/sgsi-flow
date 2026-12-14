# Changelog

## 0.17.0

- Análise assistida de anexos PDF com texto e DOCX em requisitos e controles, com extração local e prévia dos trechos antes de enviar ao provedor escolhido.
- Sugestões de coleta na Lista de verificação, citações verificadas e indicação de nova análise após alterações nas evidências. O parecer continua a cargo da equipe.
- Migração 8 para armazenar a análise mais recente de cada item e as citações por cópia.

## 0.16.0

- Assistente de IA disponível nos 23 requisitos e nos 93 controles do Anexo A. A minuta usa as perguntas e orientações do item e é aplicada por escolha da equipe ao rascunho existente.
- Sugestões de evidência em todo o catálogo, baseadas nos metadados do inventário do cliente. O vínculo confere a versão apresentada e encaminha o arquivo para revisão.

## 0.15.1

- O deploy no Ubuntu acrescenta as chaves ausentes de `.env.example` ao `.env` antes de iniciar o Docker, preservando valores existentes e apresentando as opções comentadas para configuração. O modo `--sync-env` executa somente a sincronização.

## 0.15.0

- Minuta editável do processo de política de segurança no requisito 5.2, com organização guiada local ou via provedor de IA. O usuário decide quando salvar no rascunho da avaliação.
- Sugestões de vínculo para política, aprovação e divulgação a partir dos metadados do inventário do cliente. O vínculo exige confirmação da pessoa e confere a versão e os metadados exibidos.

## 0.14.0

- Piloto de IA no requisito 5.2 com minuta de processo e orientação de coleta para política, aprovação e divulgação em um cenário fictício.
- Demonstração integrada ao requisito e opção de gerar com OpenAI, Anthropic ou um servidor de modelo local compatível com a API da OpenAI.
- Validação das respostas e configuração de provedores pelo ambiente Docker. A minuta do piloto é exibida para consulta, separada dos registros oficiais da empresa.

## 0.13.3

- Trocas de senha e desativações revogam as sessões anteriores da conta. A migração 7 mantém as contas e exige um novo login após a atualização.
- O tamanho total da requisição é limitado durante a leitura de formulários, inclusive em envios em partes. A exportação CSV trata prefixos de fórmulas como texto.
- O cadastro e o logo da organização conferem o ambiente ativo antes da gravação. A substituição do logo usa uma transação e limpa o arquivo novo se a gravação falhar.
- O Docker atualiza o `pip` antes da instalação dos pacotes. As versões mínimas de `python-multipart` e `Jinja2` incluem as correções dos avisos revisados. Os arquivos do aplicativo ficam sob propriedade de root e o serviço executa como usuário sem privilégios.

## 0.13.2

- Atalhos para adicionar usuários pelo cartão da empresa em Clientes e pela Visão geral. O cadastro avisa quando o ambiente ativo muda antes do envio.
- Guia de primeiros passos com cadastro da empresa, permissões e um exemplo de uso de documento existente no requisito 5.2.

## 0.13.1

- A construção das imagens da aplicação e do backup usa a rede do servidor por padrão para resolver o DNS ao baixar dependências. A rede de build pode ser configurada por `SGSI_BUILD_NETWORK`.

## 0.13.0

- Perfil opcional de backup diário no Docker, com horário no fuso da instalação, verificação do ZIP e retenções local e externa configuráveis.
- Publicação em armazenamento compatível com S3 e conferência do SHA-256 da cópia remota antes da retenção.
- Avisos de falha por webhook HTTPS, novas tentativas e restauração das cópias pelo fluxo de backup existente.

## 0.12.0

- Gestão do tratamento com plano, controles da SoA, avaliação de risco residual e evidência vinculada a uma versão do inventário.
- Decisão do proprietário com data, justificativa, histórico e acompanhamento na fila de pendências.
- Referências de riscos na SoA em Word. A migração 6 preserva os riscos existentes no volume Docker.

## 0.11.0

- Assistente de primeiros passos acessível pela visão geral e pelo guia, com etapas para completar os dados da empresa, aproveitar arquivos existentes e abrir a ação sugerida.
- Mostra pendências reais do inventário e orienta o cadastro ou reaproveitamento de evidências nos requisitos correspondentes.
- Usa as avaliações, os documentos e o banco da instalação existente, sem migração de esquema.

## 0.10.0

- Dossiê de auditoria em ZIP por cliente, com índice local, minuta atual da SoA, evidências aceitas e registros de auditoria, direção e ações.
- Rotina para criar e verificar backups do banco e dos anexos da instalação Docker e restaurar em um volume vazio.

## 0.9.0

- Administradores registram pareceres por anexo direto ou versão do inventário em cada requisito ou controle, com autor, data e histórico.
- A lista de verificação mostra o parecer de cada evidência. Pedidos de complemento incluem orientação e aparecem também na fila de pendências.
- Uma nova cópia do inventário começa aguardando revisão. A migração SQLite 5 preserva os arquivos e registros anteriores no volume Docker existente.

## 0.8.0

- Lista de verificação dos 23 requisitos, com busca por código ou nome, filtro por pendências e links para registrar a prática, vincular evidências e revisar a avaliação.
- Exibe pendências de documentos vinculados, auditoria interna, análise da direção e ações corretivas a partir dos registros do cliente.
- Usa o banco e o volume do Docker existentes, sem migração de esquema.

## 0.7.0

- Programa de auditoria interna com plano, resultado e achados vinculáveis a requisitos e versões do inventário.
- Registro da análise crítica pela direção, com ata vinculada e ações de acompanhamento independentes ou associadas a uma auditoria.
- Ações corretivas e de acompanhamento com responsável, prazo, situação e resultado da verificação. Auditorias e ações em aberto entram na fila de pendências.
- Migração SQLite 4 aplicada automaticamente no mesmo volume Docker.

## 0.6.0

- Histórico de arquivos e identificadores de versão no inventário, com download privado de cada cópia.
- Revisão registrada por administradores, vinculada à cópia revisada, com data e observação opcional.
- Avaliações registram as versões do inventário vinculadas no momento da confirmação. O arquivamento preserva o histórico e as cópias consultáveis.
- Migração SQLite 3 inicia o histórico com os arquivos que já estão armazenados no inventário.

## 0.5.0

- Fila com próximos passos das avaliações, revisões de documentos e riscos em aberto.
- Busca e filtros por responsável e prazo, com prioridade para atrasos e vencimentos próximos.
- As ações levam ao registro de origem e se atualizam conforme os dados cadastrados. A atualização usa o banco e o volume Docker existentes.

## 0.4.0

- Inventário privado com cadastro, atualização e download de documentos usados pela organização.
- Vínculo de um mesmo arquivo a vários requisitos e controles como evidência, com registro de auditoria.
- Guia aponta falta de evidência e pendências de versão, responsável e próxima revisão por requisito ou controle.
- Migração SQLite 2 aplicada na inicialização, com armazenamento no volume Docker existente.

## 0.3.1

- Inicialização via Docker Compose com verificação de prontidão e assistente Ubuntu que usa o Python dentro do contêiner.
- Endereço e porta de publicação configuráveis, com acesso local por padrão.
- Contexto de build restrito aos arquivos da aplicação e suporte opcional ao certificado do proxy TLS como secret do BuildKit.

## 0.3.0

- Guia com próximo passo no painel e pendências organizadas em escopo, riscos, SoA, práticas e revisão de documentos.
- Orientação prática e exemplos de evidências para cada um dos 23 requisitos do catálogo, com sugestões do toolkit quando relacionadas ao item.
- Revisão documental considera a última versão de cada modelo gerado. O guia destaca decisões ou justificativas ausentes na SoA e preserva a leitura por cliente e papel.
- O guia é calculado a partir dos registros existentes e funciona com o banco da versão anterior.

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
| P1 · Fluxo guiado | Validar os primeiros passos com usuários de uma implantação piloto. | Escopo, responsáveis e documentos do piloto. |
| P2 · Governança | Revisão da suficiência das evidências, relatórios de auditoria e vínculos entre riscos, controles e evidências. | Papéis de revisão, metodologia de risco e política de retenção. |
| P3 · Operação SaaS | PostgreSQL com isolamento reforçado, armazenamento privado de objetos, monitoração e integrações. | P0 validado, estratégia testada de migração e restauração, infraestrutura e requisitos de privacidade. |
