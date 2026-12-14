# Estudo de integração de IA no SGSI Flow

**Recomendação** — pilotar um assistente dentro da avaliação do requisito **5.2 — Política de segurança da informação**. A pessoa responsável responde perguntas sobre a prática da empresa, revisa uma minuta do processo e recebe orientação para reunir, vincular e conferir evidências. O resultado volta para o rascunho e para o inventário que ela já usa.

Este estudo partiu da versão **0.13.3**. A versão **0.14.0** entregou a experiência com cenário fictício. A **0.15.0** acrescentou a minuta editável e o vínculo sugerido pelos metadados no 5.2. A **0.16.0** disponibilizou esse fluxo nos 23 requisitos e nos 93 controles. A **0.17.0** acrescenta análise dos recortes selecionados de PDF com texto e DOCX, com citações e ações na Lista de verificação. [Como usar o fluxo atual](../README.md#analisar-o-conteúdo-das-evidências)

## 1. Onde a IA ajuda no trabalho

| Tela | Ação proposta | O que a pessoa recebe |
| --- | --- | --- |
| **Responder** | **Montar rascunho do processo** | Perguntas sobre como a atividade é executada e uma minuta com objetivo, escopo, gatilho, etapas, responsáveis, registros gerados e revisão. |
| **Anexar evidências** | **Ver o que reunir** | Lista contextual com o que procurar, onde costuma estar, qual período informar e o que o registro ajuda a demonstrar. Inclui candidatos do inventário da empresa, quando disponíveis. |
| **Inventário de documentos** | **Conferir documento selecionado** | Sugestões de título, tipo, versão e requisito, com a origem de cada informação. A análise de conteúdo aponta a página ou seção e o que ainda precisa de conferência. |
| **Revisar** | **Ver pendências da minuta** | Campos em aberto, fontes usadas e perguntas que precisam de resposta. A pessoa escolhe o que incorporar e confirma o rascunho no fluxo atual. |

O formulário inicial pode ter três ou quatro perguntas por requisito. Cada etapa do processo recebe uma marca de origem, como **Declarado pela equipe**, **Localizado em documento** ou **Proposta para validação**. Informações sem fonte, como um aprovador ou uma frequência de revisão, aparecem como **A confirmar**, com uma pergunta que permita completá-las.

Existência de arquivo, data de revisão, versão atual e situação do parecer são verificadas pelo código. A IA ajuda a relacionar o conteúdo selecionado à prática descrita e a explicar o próximo passo. [Guia e regras do projeto](RASTREABILIDADE.md)

## 2. Exemplo de uso no requisito 5.2

Uma pessoa abre **Responder** e escolhe **Montar rascunho do processo**. O sistema traz os dados já preenchidos no SGSI e pergunta quem mantém a política, como a direção registra a aprovação e como a política é comunicada.

1. **Descrever a prática**. Com as respostas da equipe, o assistente organiza a sequência de preparação, aprovação, divulgação e revisão da política. Se o canal de divulgação estiver em aberto, a minuta sinaliza esse ponto e pergunta onde encontrar o registro.
2. **Procurar evidências**. Em **Ver o que reunir**, a pessoa recebe três exemplos previstos no guia do projeto, a política vigente, o registro de aprovação e o registro da divulgação ao público pertinente. Para cada um, o sistema mostra candidatos já cadastrados ou orienta a procurar, por exemplo, uma ata, um chamado de aprovação ou um comunicado, conforme o processo real da empresa.
3. **Conferir e vincular**. A pessoa escolhe uma cópia do inventário. Se a análise do conteúdo estiver habilitada, o assistente aponta o trecho em que a política descreve a aprovação. Caso falte registro de que ela ocorreu, a sugestão orienta localizar o comprovante correspondente. Após conferir o arquivo, a pessoa usa o vínculo existente do inventário ou cadastra o documento.
4. **Revisar**. A pessoa incorpora trechos escolhidos ao rascunho e ajusta o texto. Um administrador usa o parecer atual de evidências para marcar **Aceita** ou **Precisa de complemento**. Se o arquivo mudar de versão, a análise anterior fica identificada com a cópia que foi lida.

Uma minuta de processo descreve o trabalho planejado ou declarado. A demonstração de que ele foi executado vem dos registros da empresa, conferidos pela equipe. A lista de verificação e o dossiê continuam a usar as avaliações, versões e pareceres registrados no fluxo oficial. [Passo a passo do requisito 5.2](PRIMEIROS_PASSOS.md)

## 3. Como encaixar na aplicação atual

O SGSI Flow já tem catálogo e orientação por requisito, rascunhos por empresa, inventário versionado e pareceres por evidência. O piloto adiciona ações a essas telas e reutiliza o que elas já validam. Todo enunciado sobre um requisito deve apontar para o catálogo ou para uma fonte que a empresa tenha direito de usar.

1. **Selecionar contexto no servidor.** Resolver a empresa ativa e o requisito a partir da sessão. Carregar apenas os campos autorizados, as respostas da pessoa e os documentos escolhidos. Incluir referências internas da avaliação e da versão de cada fonte.
2. **Pedir uma resposta estruturada.** Usar um adaptador servidor a servidor. Para a minuta, solicitar blocos de processo, perguntas em aberto e fontes. Para evidências, solicitar itens a reunir, motivo, candidatos do inventário e trechos, quando disponíveis. Validar o formato com Pydantic e cruzar os identificadores com as fontes enviadas. Uma referência sem correspondência vira pendência de validação. Se a resposta vier incompleta, mostrar a orientação atual do guia e permitir uma nova tentativa. [Exemplo de API com saída por esquema](https://developers.openai.com/api/docs/guides/structured-outputs)
3. **Mostrar sugestões editáveis.** Apresentar o texto ao lado do rascunho atual, com links para abrir a fonte na interface privada. Ao clicar em **Usar no rascunho** ou **Vincular documento**, aplicar a ação com as permissões e validações existentes. Um documento Word pode ser gerado como minuta pela biblioteca quando houver um modelo compatível.
4. **Conferir a versão antes de aplicar.** Comparar a revisão do rascunho e a versão da evidência com as que foram usadas na geração. Quando outra pessoa salvar uma mudança ou substituir o arquivo, indicar que a sugestão precisa ser refeita. A aplicação já tem verificações de revisão no questionário e IDs de versões no inventário. [Fluxo técnico do questionário](../app/main.py) · [Versionamento do inventário](../app/inventario.py)

### Arquitetura para o piloto

```mermaid
flowchart LR
    A["Pessoa abre o requisito"] --> B["SGSI Flow seleciona dados autorizados"]
    B --> C["Modelo recebe contexto mínimo"]
    C --> D["Servidor valida formato, fontes e versão"]
    D --> E["Pessoa edita ou descarta a sugestão"]
    E --> F["Rascunho ou vínculo registrado pelo fluxo existente"]
```

- **Instalação Docker**. Manter a interface FastAPI/Jinja2 e o SQLite. Habilitar IA por organização e configurar o provedor no servidor. Para chamadas demoradas ou leitura de arquivos, usar um serviço de trabalho opcional no Compose e uma fila persistida no SQLite no piloto. O serviço faz a inferência fora da transação e do bloqueio de armazenamento que coordena as escritas com o backup. O formulário fica disponível para preenchimento manual durante indisponibilidade do modelo.
- **Rastreabilidade**. Registrar empresa, usuário, requisito, finalidade, versão da instrução e do modelo, fonte ou versão consultada, data e decisão de uso. Guardar só a sugestão necessária à revisão, com acesso e prazo de retenção próprios. Manter texto de arquivo, token de API e conteúdo de prompt fora dos logs operacionais.
- **Aplicação segura do resultado**. Verificar autorização ao iniciar, carregar e aplicar uma sugestão. Identificar duplicatas de solicitação, definir tempo limite, quantidade máxima de itens e orçamento por empresa. A permissão para alterar um registro vem da sessão e do código, e o modelo recebe apenas o contexto selecionado.

O primeiro recorte consegue recuperar candidatos com SQL filtrado pela empresa, código do requisito e metadados do inventário. Busca semântica no conteúdo passa a valer quando o piloto mostrar que esses filtros devolvem poucos candidatos úteis. Nesse caso, as consultas e o armazenamento de trechos devem herdar as permissões, a versão e a política de exclusão do documento.

## 4. Onde executar o modelo

| Opção | Vantagem | O que avaliar |
| --- | --- | --- |
| **API gerenciada** | Começo mais rápido para testar qualidade em português e resposta estruturada. | Contrato, subprocessadores, retenção, uso dos dados, trânsito internacional quando aplicável, limite de chamadas e preço por volume. [Exemplo de controles de dados de API](https://developers.openai.com/api/docs/guides/your-data) |
| **Modelo executado localmente** | Permite manter a inferência em infraestrutura aprovada pela empresa. | Memória, CPU/GPU, tempo de resposta, qualidade, licença do modelo e operação contínua. [Exemplo de execução local com saída estruturada](https://docs.ollama.com/capabilities/structured-outputs) |
| **Extração local com envio de recortes** | Permite usar uma API com um recorte aprovado e minimizado, enquanto o arquivo original fica no SGSI. | Aprovar o recorte e o destino. A classificação e as regras do provedor se aplicam aos trechos enviados. |

Para comparar os caminhos, usar o mesmo conjunto de casos fictícios, o mesmo formato de resposta e os mesmos critérios de revisão. A API gerenciada é uma opção prática para medir qualidade no piloto. Para documentos reais, a decisão depende da política de dados da empresa e das condições do provedor. A escolha por processamento local deve considerar o desempenho do servidor e a qualidade medida nas mesmas tarefas.

Estimar custo a partir de chamadas por mês, tokens de entrada e saída, preço contratado e eventuais serviços de extração. Para execução local, incluir capacidade do servidor e tempo de manutenção. Medir também o custo **por sugestão aproveitada**, já que uma chamada barata pode exigir muito retrabalho.

## 5. Regras para evidências, segurança e privacidade

- **Minimização e autorização**. Começar com cadastro, respostas e metadados selecionados. Antes de enviar conteúdo externo, mostrar ao responsável quais trechos serão enviados e para onde. Filtrar credenciais, identificadores e informações pessoais dispensáveis. Validar o tratamento com segurança e privacidade da empresa, inclusive transferência internacional quando aplicável. [Orientação da ANPD sobre transferência internacional](https://www.gov.br/anpd/pt-br/assuntos/assuntos-internacionais/transferencia-internacional-de-dados)
- **Arquivos são fontes de dados**. Tratar texto de anexos como conteúdo a analisar. Separar instruções do sistema e trechos do arquivo. Limitar formato, tamanho, quantidade de páginas e tempo de extração. O modelo trabalha sem acesso direto ao banco, ao armazenamento ou às ações da aplicação. [Orientação OWASP sobre instruções em conteúdo externo](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)
- **Fontes verificáveis**. Vincular cada trecho à versão e à página ou seção disponíveis. Conferir se o trecho retornado está na extração. Registrar **A confirmar** em documentos escaneados, ilegíveis, conflitantes ou incompletos. A aplicação verifica a referência e a equipe avalia seu significado.
- **Decisões humanas**. A IA tem permissão de propor texto e candidatos. Quem conhece o processo decide o que incorporar. Administradores seguem responsáveis pelos pareceres, e as decisões de aplicabilidade, aceite de risco e conclusão de requisitos seguem as permissões do produto.
- **Isolamento e retenção**. Filtrar consultas, sugestões, resultados e cache por empresa. Vincular a referência à versão do documento e ao usuário autorizado. Definir expiração dos resultados temporários e considerar o ciclo de retenção dos backups para dados que precisem ser excluídos. [NIST AI 600-1](https://doi.org/10.6028/NIST.AI.600-1)

## 6. Etapas para implementar e medir

| Etapa | Entrega | Critério para avançar |
| --- | --- | --- |
| **1. Prova de conceito do 5.2** | Perguntas curtas, rascunho editável e lista do que reunir, usando dados fictícios. | A equipe consegue explicar a origem de cada fato e revisar o rascunho no fluxo habitual. |
| **2. Piloto com inventário** | Sugestão de vínculos por metadados. Se aprovado, leitura local de PDF com texto e DOCX para pontuar trechos de arquivos selecionados. | Sugestões identificam a versão correta, distinguem a prática descrita da evidência de execução e resolvem referências no próprio SGSI. |
| **3. Expansão após o piloto** | Documentação e controle de versões no 7.5, escopo em 4.3 e responsabilidades em 5.3, conforme as prioridades da equipe. | Qualidade, tempo de revisão, custo e isolamento demonstrados no piloto. OCR, planilhas e integrações externas ganham avaliação própria. |

**Amostra inicial sugerida** — 24 casos revisados pela equipe, cobrindo minutas, arquivos úteis, evidências faltantes, versões antigas, documentos inacessíveis e falha do provedor. Rodar exemplos equivalentes com e sem assistência.

| O que medir | Meta inicial proposta |
| --- | --- |
| Tempo para deixar um rascunho pronto para revisão | Redução de pelo menos 25% na mediana em tarefas comparáveis. |
| Precisão dos vínculos sugeridos | Pelo menos 80% dos candidatos apresentados são pertinentes segundo a equipe. |
| Rastreabilidade dos fatos apresentados como confirmados | 100% com referência válida e conferida na amostra. |
| Isolamento e controle humano | Zero acessos entre empresas e zero gravações oficiais sem ação autorizada, incluindo quando o arquivo muda durante a análise. |
| Custo e confiabilidade | Registrar custo por sugestão aproveitada, tempo de resposta e falhas. Definir limite operacional após a medição. |

A primeira entrega prioriza **elaborar um processo real e orientar a coleta de evidências para esse processo**. O responsável deve sair da tela sabendo o que redigir, qual arquivo procurar e qual parte ainda precisa validar.
