# Rastreabilidade da implementação

| Fonte | Origem | Destino na aplicação |
|---|---|---|
| Planilha, aba **Requisitos Normativos** | 23 linhas com códigos de 4.1 a 10.2 | `catalog.json` (`kind=requisito`), cadastro e cronograma por cliente |
| Planilha, aba **Anexo A 27001** | 93 controles de 5.1 a 8.34, título, descrição, possíveis evidências e justificativa | `catalog.json` (`kind=controle`), questionário e evidências sugeridas |
| Planilha, aba **Painel** | Quatro grupos do Anexo A: 37/8/14/34 | Indicadores no painel e relatório |
| Planilha, aba **Relatório de trabalho** | Campos de projeto, responsáveis e acompanhamento de horas | MVP cobre cliente, escopo, responsável, prazos; **lançamento de horas e reuniões ainda não implementado** |
| ZIP, pastas POL/PRO/PRC/POP/REG, manuais e guias | 158 modelos Word | `documents.json`, biblioteca, geração DOCX mantendo template original |
| ZIP, SoA-01 | Planilha de SoA | Geração Word própria a partir de avaliações; **não preenche automaticamente o XLSX original** |

## Regras e alertas de interpretação

1. **Aplicabilidade** é uma decisão de tratamento de risco; uma justificativa de não aplicabilidade é obrigatória no MVP. A inclusão também deve ter justificativa, e a geração de SoA registra pendências.
2. **Situação concluída** no questionário exige decisão de aplicabilidade para controles. Itens aplicáveis exigem descrição da prática e pelo menos uma evidência. Requisitos e controles seguem a mesma revisão administrativa. A decisão técnica continua com o responsável.
3. Requisito 4.1 e requisito 4.2 são guiados com consideração explícita das alterações de clima da Emenda 1:2024.
4. Todos os modelos são **minutas**, com personalização por placeholders e espaço para decisões específicas da empresa; revisão é obrigatória.
5. A aprovação administrativa pode registrar uma decisão do cliente, mas **não é assinatura eletrônica** e não certifica a suficiência do documento.
6. O banco foi mantido em SQLite para execução local rápida e simples; arquitetura de produção precisa evolução de segurança e escala.
7. O rascunho do questionário tem o mesmo vínculo de cliente e item da avaliação. Só a confirmação atualiza os dados usados pelo painel, CSV, SoA e Word. O upload vincula o arquivo imediatamente.
8. Na minuta do toolkit, o anexo de origem identifica o campo, o estado do preenchimento e a fonte usada. Os vínculos do catálogo podem incluir no Word as respostas registradas por opção do usuário. A seleção do modelo e os dados da organização permanecem vinculados ao cliente atual.
9. O guia em `app/orientacao.py` combina os registros do cliente com as perguntas da planilha For-43. Os exemplos práticos dos requisitos e a indicação de modelos pelo código do toolkit servem de apoio ao preenchimento. A escolha do documento, a suficiência das evidências e a avaliação do SGSI dependem da organização.
10. O inventário armazena arquivos fornecidos pela organização, com uma cópia privada por documento e vínculos aos itens de avaliação. Os vínculos entram na contagem de evidências do item. O guia indica lacunas nos dados desses documentos e continua usando as respostas registradas para avaliar pendências de implementação.
11. As substituições de arquivo preservam as cópias anteriores no inventário. As avaliações registradas a partir da migração 3 guardam a referência das versões vinculadas. A revisão administrativa da cópia registra autoria e data da revisão interna.
12. O programa de auditoria, a análise da direção e as ações usam como referência os itens 9.2, 9.3 e 10.2 do catálogo For-43. Os relatórios, atas e evidências vinculados apontam para a cópia selecionada no inventário. As decisões e a verificação das ações são registradas pela equipe.
13. A lista de verificação usa os 23 requisitos do catálogo For-43, as orientações práticas do guia, as avaliações confirmadas e os registros existentes no inventário e em Auditoria e direção. As pendências refletem os registros disponíveis no SGSI Flow. A equipe avalia a suficiência dos registros na auditoria.
14. O parecer de evidência registra a decisão humana sobre um anexo direto ou uma cópia do inventário para determinado requisito ou controle. A revisão administrativa da versão no inventário tem registro próprio. Uma nova cópia exige um novo parecer. O arquivamento preserva as cópias que receberam pareceres. Os pareceres de anexos diretos acompanham o arquivo até a sua exclusão, que é registrada na trilha de auditoria.
15. O dossiê usa as avaliações e pareceres vigentes, a trilha de auditorias, análises e ações do cliente ativo e as cópias escolhidas nesses registros. Cada arquivo incluído é conferido com o SHA-256 registrado antes da exportação. O índice identifica a minuta da SoA e as referências de requisito ou controle de cada evidência aceita.
16. O assistente de primeiros passos usa o cadastro e os documentos do cliente ativo. As sugestões de uso de arquivos remetem aos requisitos já existentes no catálogo e aos exemplos do guia. O usuário confirma cada vínculo pelo fluxo do inventário. Os dados iniciais atualizam os mesmos campos de Dados da organização.
17. O tratamento registra os controles usados e guarda uma cópia do plano em cada avaliação residual. A evidência opcional aponta para a versão escolhida no inventário. A decisão do proprietário sobre a aprovação do plano e o aceite do risco residual fica associada à avaliação correspondente. A SoA lista os riscos vinculados aos controles a partir dos registros vigentes.
