# SGSI Flow · Plataforma web ISO/IEC 27001

**MVP funcional de implantação de SGSI**, construído a partir da planilha *For-43 — Cronograma de Implementação e Anexo A* e do arquivo *ISO 27001 ToolKit.zip* fornecidos pelo usuário.

Já tem acesso à aplicação? Consulte o [guia de primeiros passos](docs/PRIMEIROS_PASSOS.md) para cadastrar sua empresa, criar contas para a equipe e trabalhar o primeiro requisito.

Para montar minutas e encontrar candidatos a evidência, veja o [assistente de IA em requisitos e controles](#assistente-de-ia-em-requisitos-e-controles).

## Funcionalidades já implementadas

- Autenticação por e-mail e senha, hash PBKDF2-SHA256 (600 mil iterações), sessões assinadas, proteção CSRF em formulários.
- Gestão **multiempresa (multi-tenant)**: cada cliente tem seus próprios 116 itens, usuários, evidências, riscos, documentos e histórico.
- Perfis: administrador da plataforma, administrador do cliente, colaborador (edição) e visualizador (consulta).
- Painel de progresso, filtros, responsáveis, prazos e situação de cada requisito.
- Guia de implementação com próximo passo sugerido, informações a reunir, exemplos de evidências e modelos relacionados.
- Assistente de primeiros passos com dados da empresa, orientação para aproveitar documentos existentes e sugestões a partir dos registros do cliente.
- Lista de verificação dos 23 requisitos com registros existentes, pendências, exemplos e links para resolver cada ponto.
- Pareceres por evidência em cada requisito ou controle, com histórico, autor, orientação para complemento e vínculo à cópia revisada.
- Dossiê de auditoria em ZIP para administradores, com SoA, evidências aceitas e registros de auditoria, direção e ações.
- Fila de pendências com responsáveis e prazos, busca por código ou contexto e links diretos para a avaliação, o documento ou o risco.
- Programa de auditoria interna, achados e ações corretivas, análises da direção e acompanhamento de suas decisões.
- Inventário privado de documentos existentes, com versão, responsável, próxima revisão e vínculos reutilizáveis como evidência.
- Questionário guiado em três etapas, com rascunho por cliente e item, retomada pelo catálogo e revisão antes de confirmar.
- **23 requisitos das cláusulas 4–10**; perguntas de avaliação por requisito (incluindo análise de mudanças climáticas em 4.1 e 4.2).
- **93 controles do Anexo A**: 37 organizacionais, 8 de pessoas, 14 físicos e 34 tecnológicos, com descrições e evidências sugeridas da planilha.
- Upload e download privado de PDF, PNG, JPG, DOCX, XLSX, CSV e TXT de até 12 MB, com hash SHA-256, descrição, autoria e registro de ações.
- Decisão de aplicabilidade, com justificativa obrigatória para exclusão de controle; geração de **Declaração de Aplicabilidade (SoA)** em Word.
- Tratamento de riscos com avaliação inicial e residual, plano, controles da SoA, evidência versionada e decisão do proprietário.
- Biblioteca de **158 modelos DOCX**, incluindo **39 políticas**, do toolkit original; campos editáveis, substituição de placeholders, limpeza das caixas de orientação e anexo de contexto e rastreabilidade.
- Geração de versões DOCX personalizadas, download, origem dos campos preenchidos, lista de pendências e aprovação administrativa manual.
- Exportação CSV, histórico das principais alterações, cadastro e marca própria do cliente (nome, escopo, logo, cor).

> **Importante:** Este é um MVP para **uso interno/piloto**, não um sistema homologado ou certificado. A conclusão no painel não constitui demonstração de conformidade ou certificação ISO 27001. Os modelos gerados são **minutas** e devem ser revisados e aprovados pela empresa.

## Subir com Docker Compose

Com Docker Engine e o plugin Docker Compose v2 instalados, abra a pasta do projeto e execute no Ubuntu:

```bash
./iniciar_ubuntu.sh
```

Na primeira execução, informe o e-mail do administrador. O assistente cria o `.env` privado com uma senha inicial e uma chave de sessão, constrói a imagem e aguarda o serviço ficar saudável. O Python roda dentro do contêiner. Abra **http://localhost:8000** e entre com as credenciais exibidas no terminal.

No Ubuntu, o script consulta `.env.example` antes do Compose e acrescenta ao `.env` apenas as chaves ausentes. Ele preserva os valores existentes e insere as opções de IA e backup como comentários. Para conferir e editar as novas chaves antes de reiniciar os serviços, execute `./iniciar_ubuntu.sh --sync-env`.

**Configuração manual (qualquer sistema com Docker Compose):**

1. Abra um terminal na raiz do repositório, na pasta que contém `docker-compose.yml`.
2. Copie `.env.example` para `.env` e preencha `ADMIN_EMAIL`, `ADMIN_PASSWORD` (ao menos 12 caracteres) e `SESSION_SECRET` (valor aleatório com pelo menos 32 caracteres).
3. Execute `chmod 600 .env` (Linux) para restringir o acesso ao arquivo.
4. Execute `docker compose up --build -d --wait`.
5. Abra **http://localhost:8000** e entre com as credenciais configuradas.
6. Na tela **Clientes**, crie a primeira empresa. Em **Usuários e acessos**, crie o administrador e os colaboradores desse cliente.

A porta é publicada em `127.0.0.1` por padrão. Em caso de conflito, ajuste `APP_PORT` no `.env`. `APP_BIND_HOST` define o endereço da máquina que recebe as conexões. Em instalações com proxy HTTPS, mantenha a aplicação em uma interface apropriada ao proxy e configure `COOKIE_SECURE=true`.

Os arquivos de evidência e do inventário podem ter até 12 MiB, e o logo pode ter até 2 MiB. O limite da requisição inclui 1 MiB para os campos e o formato do formulário. Para permitir arquivos desse tamanho atrás do Nginx, use `client_max_body_size 13m;` no bloco da aplicação.

O banco e os arquivos privados ficam no volume `sgsi_data`. Para atualizar no Ubuntu, mantenha a pasta e o nome do projeto Compose da instalação e execute `git pull --ff-only` e `./iniciar_ubuntu.sh`. Para um deploy com arquivos Compose adicionais, execute primeiro `./iniciar_ubuntu.sh --sync-env` e depois o comando Compose da sua instalação. `docker compose ps` mostra o estado do serviço e `docker compose logs -f web` acompanha os logs. `docker compose down` para os contêineres e preserva o volume. A opção `--volumes` remove os dados.

A construção das imagens da aplicação e do backup usa a rede e o DNS do servidor para baixar as dependências do PyPI. Se a rede padrão do builder for necessária na sua instalação, defina `SGSI_BUILD_NETWORK=default` no `.env`.

Se a rede corporativa usa uma autoridade certificadora própria no proxy TLS, forneça ao build o certificado validado pelo administrador da rede. Em um arquivo `compose.ca.yml` local, configure:

```yaml
services:
  web:
    build:
      secrets: [pip_ca]
  backup:
    build:
      secrets: [pip_ca]
secrets:
  pip_ca:
    file: /caminho/para/ca-da-rede.pem
```

Execute `docker compose -f docker-compose.yml -f compose.ca.yml up --build -d --wait`. O certificado é montado apenas durante a instalação das dependências e a verificação TLS permanece ativa.

## Iniciar sem Docker (Ubuntu, Python 3.12+)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export ADMIN_EMAIL="admin@seu-dominio.com.br"
export ADMIN_PASSWORD="uma-senha-real-e-forte"
export SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Usar uma `SESSION_SECRET` estável para não invalidar sessões ao reiniciar. O primeiro administrador é criado automaticamente quando o banco está vazio. As credenciais **não são enviadas por e-mail**: o administrador transmite a senha inicial por canal seguro e o usuário pode alterá-la em **Minha conta**.

## Fluxo recomendado ao cliente

Na **Visão geral**, clique em **Primeiros passos**. O assistente começa na etapa mais útil conforme os dados já registrados. Em **Dados da empresa**, administradores podem preencher o escopo do SGSI, o responsável e quem aprova as decisões. É possível salvar uma parte dos dados e completar o restante depois.

Em **Documentos existentes**, selecione um tipo de arquivo que a empresa já tem. Para uma política de segurança, por exemplo, o assistente indica o requisito **5.2** e oferece a opção de vincular um arquivo já cadastrado ou cadastrar e vincular um novo. Confira se o documento serve ao requisito antes de registrar o vínculo. A seção do inventário mostra arquivos que precisam de vínculo, versão, responsável ou próxima revisão. Em **Próximos passos**, veja o que falta no cadastro ou nos arquivos e abra a ação sugerida. Com os dados iniciais preenchidos, o assistente pode sugerir retomar uma avaliação que já tem evidência.

Abra **Guia de implementação** no menu lateral. A página acompanha escopo e responsabilidades, riscos, Declaração de Aplicabilidade (SoA), práticas e evidências e revisão de documentos. Ela usa as avaliações confirmadas para mostrar o que falta registrar e indica rascunhos disponíveis aos editores. A ordem é sugerida e todas as etapas podem ser abertas. Use **O que reunir** em cada requisito para identificar as informações e os registros que já existem na empresa.

Em **Lista de verificação**, pesquise um requisito pelo código ou nome, ou filtre por situação. Abra o requisito para ver a prática descrita, as evidências vinculadas, a situação da avaliação e os pontos que ainda precisam de ação. Cada ponto informa o que fazer e leva à tela correspondente. A lista também indica dados faltantes ou revisão vencida em documentos vinculados e traz registros de auditoria, direção e ações corretivas quando relacionados ao requisito. No 9.3, por exemplo, a lista mostra se a reunião foi registrada e indica onde vincular a ata. As informações da avaliação vêm da última versão confirmada. A organização avalia a suficiência das evidências e o atendimento aos requisitos.

Na etapa **Evidências** de um requisito ou controle, administradores podem abrir o arquivo e usar **Registrar parecer** para marcar **Aceita** ou **Precisa de complemento**. Ao pedir complemento, descreva qual documento ou informação falta. A **Fila de pendências** mostra a orientação, o responsável e o prazo definidos na avaliação e um link para o arquivo. A **Lista de verificação** também mostra evidências aguardando revisão nos requisitos das cláusulas 4 a 10. Colaboradores podem anexar o complemento e solicitar à equipe revisora um novo parecer. Se um documento do inventário mudar de versão, a nova cópia fica **Aguardando revisão** e os pareceres da anterior ficam no histórico. Cada parecer vale para o arquivo e o requisito ou controle em que foi registrado. Ele acompanha a revisão pela equipe e a situação da avaliação continua sendo atualizada no fluxo normal.

Abra **Fila de pendências** para distribuir o trabalho. Filtre pelo responsável cadastrado, pelo prazo ou por uma palavra-chave. A fila mostra primeiro os atrasos e os vencimentos dos próximos sete dias. Cada linha leva ao registro em que a equipe acompanha e resolve a ação. A fila é atualizada a partir das avaliações confirmadas, dos registros de risco, das revisões do inventário e das pendências do guia. Um documento que atende vários requisitos aparece uma vez, com as referências vinculadas. Os prazos de revisão usam o fuso `SGSI_TIMEZONE`, com `America/Sao_Paulo` como padrão.

Em **Auditoria e direção**, organize a preparação interna do SGSI.

1. Planeje a auditoria com a data, o auditor, o escopo e os critérios. Durante a execução, registre o que foi observado e associe o requisito, controle ou a cópia do documento de evidência quando pertinente.
2. Organize as ações por achado, com responsável e prazo. Registre a correção e a causa quando aplicáveis. Para encerrar uma ação, registre o resultado da verificação e vincule, quando disponível, a cópia do documento que o demonstra. Uma ação de não conformidade também requer a causa identificada.
3. Registre a reunião da direção, os participantes, as informações analisadas e as decisões. Vincule a ata do inventário e a auditoria relacionada quando houver. Adicione ações de acompanhamento às decisões.
4. A fila mostra as auditorias em aberto, as não conformidades que ainda precisam de ação e as ações em andamento. Use os registros para atualizar as avaliações de 9.2, 9.3 e 10.2 conforme a análise da equipe.

Em **Inventário de documentos**, cadastre a política, ata, planilha ou outro arquivo que a empresa já utiliza. Registre tipo, versão, responsável e próxima revisão conforme os dados disponíveis. Vincule o mesmo arquivo aos requisitos e controles pertinentes a partir do inventário ou da etapa **Evidências**. O guia mostra ausência de evidência na tarefa de avaliação e indica versão, responsável, data ausente ou revisão vencida em **Documentos e revisão**, por requisito ou controle. Um vínculo entra na contagem de evidências. A equipe confere se o arquivo é suficiente e atual antes de confirmar a avaliação.

Ao substituir o arquivo ou alterar o identificador da versão, o inventário cria uma nova cópia no histórico. Os vínculos ativos passam a apontar para a cópia atual. Administradores podem registrar a revisão de cada cópia, com data, responsável e observação opcional. O histórico da avaliação mostra as cópias do inventário que estavam vinculadas a cada confirmação após a atualização e dá acesso ao arquivo correspondente.

Documentos com histórico de versões, revisões ou uso em avaliações são arquivados ao serem retirados do inventário ativo. As cópias históricas permanecem disponíveis em **Ver arquivados**. A remoção é bloqueada quando retiraria a última evidência de uma avaliação aplicável concluída.

1. Administrador cria e configura a organização (setor, CNPJ, escopo, responsáveis, aprovador e marca).
2. Em **Requisitos** ou **Controles**, abra um item e descreva como a organização o implementa. Para controles, indique a aplicabilidade e justifique a decisão. **Salvar rascunho** permite sair e retomar pelo catálogo. O rascunho fica disponível a quem pode editar aquele cliente. Painel, SoA e relatórios continuam usando a avaliação registrada.
3. Em **Evidências**, anexe os arquivos pertinentes. O arquivo fica imediatamente vinculado ao item. Em **Revisar**, confira a resposta, resolva as pendências e clique em **Confirmar avaliação**. Para concluir um item aplicável, registre a prática e anexe pelo menos uma evidência. Um controle não aplicável requer justificativa. Um novo acesso retoma em evidências quando faltam anexos e segue para revisão quando há anexo cadastrado ou o controle foi marcado como não aplicável.
4. Em **Gestão de riscos**, registre a avaliação inicial, o responsável e o plano de ação. Relacione os códigos dos controles usados. A tela do controle leva aos riscos vinculados e a SoA em Word inclui essas referências. Depois de executar o tratamento, informe a probabilidade e o impacto residuais, descreva o que foi verificado e vincule a cópia da evidência no inventário, quando disponível. Um administrador registra o nome, a data e a justificativa da decisão do proprietário do risco. O proprietário pode aprovar o plano e aceitar o risco residual ou solicitar reavaliação. As avaliações aguardando decisão aparecem na fila. Alterações do plano ou novas avaliações preservam os registros anteriores no histórico.
5. Na biblioteca, escolha um modelo, confira as fontes indicadas e preencha as particularidades. Os campos vazios com valor sugerido usam a fonte exibida. Campos genéricos de nomes, cargos e datas precisam de preenchimento explícito quando o contexto não determina o valor. O Word inclui um anexo com origem dos valores e campos pendentes. É possível incluir as respostas já registradas dos itens vinculados ao modelo, mediante seleção no formulário.
6. Revisa campos pendentes e o conteúdo efetivo, emite nova versão caso necessário e registra a aprovação (não substitui assinatura formal).
7. Exporta a SoA e o relatório CSV para acompanhamento e auditoria.

Em **Relatórios & SoA**, um administrador pode clicar em **Baixar dossiê**. Extraia o ZIP e abra `indice.html`. A exportação inclui a minuta da SoA com as decisões vigentes, as evidências atuais com parecer **Aceita**, as auditorias, os achados, as análises da direção e as ações corretivas e de acompanhamento. Os anexos associados diretamente a esses registros, como a ata e o relatório, aparecem junto ao registro correspondente na cópia selecionada. O dossiê reúne os dados do cliente ativo e pode ser aberto offline.

## Estrutura de projeto

```
app/main.py             Rotas e regras de acesso
app/db.py               Banco SQLite, isolamento por cliente, contas e auditoria
app/documentos.py       Personalização do toolkit e geração Word/SoA
app/templates/          Telas HTML, Jinja2
app/static/             Estilo e interações básicas, sem CDN
app/data/catalog.json   116 requisitos/controles extraídos da planilha
app/data/documents.json 158 modelos DOCX, campos e vínculos
app/assets/toolkit.zip  ZIP original do usuário (modelos de documentos)
app/assets/cronograma_original.xlsx Planilha de referência original
```

## Assistente de IA em requisitos e controles

Dentro da empresa, abra qualquer item em **Requisitos 4–10** ou **Controles do Anexo A** e clique em **Assistente de IA**. Administradores e colaboradores têm acesso ao fluxo nos 23 requisitos e nos 93 controles. A tela traz a pergunta de avaliação e as orientações do catálogo daquele item.

1. Responda às perguntas e escolha **Organização guiada no SGSI Flow** ou um provedor de IA configurado. Clique em **Montar minuta para edição**. Etapas em branco ficam **A confirmar**. Ao selecionar um provedor, o SGSI Flow envia as quatro respostas digitadas e a orientação do item do catálogo.
2. Revise a **Minuta editável** e clique em **Salvar no rascunho**. O texto entra no campo de prática da empresa. Para controles, a decisão de aplicabilidade e sua justificativa são registradas na avaliação pela equipe. Confirme o rascunho pela etapa **Revisar** quando o trabalho estiver pronto.
3. Em **Sugestões de vínculo pelo inventário**, confira o título, tipo, versão e situação da revisão. O SGSI Flow cruza metadados dos documentos ativos da empresa com o código, tema ou exemplos de evidência do item. Abra o documento, confirme que ele serve e clique em **Vincular**. A aplicação pede nova conferência se a cópia ou os metadados mudarem. O administrador registra o parecer na etapa **Anexar evidências**.

Os metadados ficam no SGSI Flow durante a geração da minuta. O fluxo usa o rascunho e os vínculos existentes no banco Docker.

### Piloto de IA no requisito 5.2

Para conhecer a interface com dados fictícios, abra o requisito **5.2** e clique em **Experimentar piloto de IA**. Colaboradores e administradores podem escolher **Demonstração pronta** para ver a minuta e a lista de evidências com um cenário fictício.

A geração usa os fatos fictícios mostrados na página. A minuta e as orientações aparecem na tela para consulta. O registro de evidências e a confirmação do requisito são feitos pelo responsável nas etapas da avaliação. [Estudo de integração de IA](docs/ESTUDO_INTEGRACAO_IA.md)

### Configurar provedores no Docker

Preencha somente as opções que quer habilitar no `.env` da instalação. Colaboradores e administradores das empresas usam os provedores configurados nessa instalação. Use o identificador de um modelo disponível na sua conta ou no servidor local. As chaves ficam no `.env` privado do servidor.

| Provedor | Variáveis | Capacidade usada |
| --- | --- | --- |
| OpenAI | `OPENAI_API_KEY`, `SGSI_IA_OPENAI_MODELO` | Chat Completions com saída por esquema JSON. |
| Anthropic | `ANTHROPIC_API_KEY`, `SGSI_IA_ANTHROPIC_MODELO` | Messages API com chamada de ferramenta forçada para devolver os campos da minuta. |
| Modelo local | `SGSI_IA_LOCAL_URL`, `SGSI_IA_LOCAL_MODELO`, `SGSI_IA_LOCAL_API_KEY` quando exigida | API compatível com `/v1/chat/completions` e modo JSON. A URL termina em `/v1`. |

Exemplo de configuração. Substitua os valores das chaves e modelos pelas opções da sua instalação.

```dotenv
# OpenAI
OPENAI_API_KEY=
SGSI_IA_OPENAI_MODELO=gpt-4.1-mini

# Anthropic
ANTHROPIC_API_KEY=
SGSI_IA_ANTHROPIC_MODELO=claude-sonnet-4-6

# Modelo já disponível no Ollama, LM Studio ou servidor compatível
SGSI_IA_LOCAL_URL=http://ollama:11434/v1
SGSI_IA_LOCAL_MODELO=qwen2.5:7b
SGSI_IA_LOCAL_API_KEY=
```

Para o modelo local, use um endereço alcançável **de dentro do contêiner web**. O exemplo `ollama` é o nome do serviço em uma rede Docker compartilhada. Se o serviço estiver no host Linux, pode mapear o endereço com um arquivo `compose.ia-local.yml`.

```yaml
services:
  web:
    extra_hosts:
      - "host.docker.internal:host-gateway"
```

Nesse caso, use `SGSI_IA_LOCAL_URL=http://host.docker.internal:11434/v1` e permita que o serviço local receba conexões pela rede Docker. Mantenha o acesso ao servidor de modelos na rede privada. A forma padrão de aplicar as novas configurações é `docker compose up --build -d --wait`. Quando usar o arquivo adicional, inclua-o nos comandos da instalação com `docker compose -f docker-compose.yml -f compose.ia-local.yml up --build -d --wait`.

Ao gerar com OpenAI ou Anthropic, aplicam-se os limites e custos da conta configurada. A interface mostra erros de autenticação, configuração ou resposta do modelo, e permite voltar para a demonstração. [OpenAI](https://developers.openai.com/api/docs/guides/structured-outputs) · [Anthropic](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools) · [Ollama](https://docs.ollama.com/api/openai-compatibility)

### Analisar o conteúdo das evidências

1. Abra um requisito ou controle e vá a **Anexar evidências → Analisar evidências**. Escolha o provedor e selecione até três PDFs com texto ou DOCX, entre anexos diretos e cópias vinculadas do inventário.
2. Clique em **Preparar prévia dos trechos**. O SGSI Flow extrai o texto localmente e mostra os recortes e a origem. Depois da conferência, clique em **Enviar estes trechos e analisar** para enviar somente o texto exibido, junto com a orientação do catálogo. Use um modelo na rede privada da empresa quando o documento exigir processamento interno.
3. Confira o resultado. Os achados citam a página ou a seção e o parágrafo. As sugestões de complemento trazem uma próxima ação na tela e na **Lista de verificação** do requisito. Cada análise registra o último conjunto selecionado por item. Se um arquivo anexado ou vinculado mudar, a lista pede nova análise. Os pareceres continuam a ser registrados por administradores em **Anexar evidências**.

A prévia mostra até três recortes por arquivo, a partir das primeiras 25 páginas do PDF ou dos primeiros 250 parágrafos do DOCX. PDFs escaneados, prints e arquivos sem texto extraído são encaminhados para conferência manual. A análise descreve o que foi encontrado nos recortes, e a equipe avalia a suficiência dos registros. O banco guarda os achados e suas citações sob as permissões da empresa.

## Atualizar o banco do piloto

Faça uma cópia do banco SQLite e do diretório privado de arquivos antes da atualização. A migração 3 inicia o histórico com a cópia armazenada de cada documento. A migração 4 adiciona os registros de auditoria e direção. A migração 5 adiciona os pareceres de evidências. A migração 6 adiciona as avaliações residuais e decisões de risco, preservando os riscos existentes. A migração 7 vincula as sessões à conta e exige um novo login na primeira atualização para a versão 0.13.3. A migração 8 cria a tabela de análises de evidências. O esquema é versionado por `PRAGMA user_version`. Use a mesma configuração de banco, armazenamento e sessão da instalação anterior. No Docker, mantenha o projeto Compose e o volume `sgsi_data`.

## Backup e restauração no Docker

Execute na pasta do projeto em Linux, com o Compose e a imagem da versão atual já construída. O backup reúne o banco SQLite e os arquivos privados **de todos os clientes da instalação**. Guarde o ZIP e uma cópia do `.env` em local protegido, com acesso restrito. O arquivo `.env` é guardado separadamente do ZIP.

Para manter os arquivos e o banco no mesmo ponto do tempo, pare o serviço enquanto cria a cópia. Use um nome novo a cada execução.

```bash
docker compose stop web
./scripts/backup_docker.sh criar "$HOME/sgsi-$(date +%F-%H%M).sgsi.zip"
docker compose up -d --wait
```

Para conferir um backup, informe o nome do arquivo criado. A verificação confere os hashes, a integridade do SQLite e a presença dos anexos referenciados. Pode ser feita com o serviço em funcionamento.

```bash
./scripts/backup_docker.sh verificar "$HOME/sgsi-AAAA-MM-DD-HHMM.sgsi.zip"
```

Para recuperar a instalação ou testar a cópia, use um novo nome de projeto Compose e uma porta livre. Faça isso em um novo terminal, com o `.env` original disponível. Mantenha o serviço de recuperação parado até concluir a restauração. A rotina exige um volume vazio.

```bash
export COMPOSE_PROJECT_NAME=sgsi-recuperacao
export APP_PORT=8010
docker compose build web
./scripts/backup_docker.sh restaurar "$HOME/sgsi-AAAA-MM-DD-HHMM.sgsi.zip"
docker compose up -d --wait
```

Abra **http://localhost:8010** com uma conta existente no backup. Confira o cliente, o histórico e o download de uma evidência antes de usar a instalação recuperada. Execute o backup e o teste de restauração de acordo com a frequência definida pela organização.

### Backup automático com cópia externa

O perfil `backup` do Compose cria uma cópia diária do banco e dos anexos, verifica o ZIP e confere o SHA-256 do arquivo lido de volta do armazenamento S3. O serviço web continua em execução e as alterações aguardam durante a criação da cópia. A transferência e a retenção ocorrem depois. Reserve espaço para os ZIPs e a extração temporária usada na verificação.

Configure um **bucket privado fora do servidor da aplicação** e escolha um prefixo exclusivo para esta instalação. A credencial precisa listar o prefixo, ler, gravar, excluir e concluir ou abortar uploads multipart dos objetos da instalação. Use um receptor que aceite `POST` HTTPS com JSON para receber avisos de falha. Preencha as variáveis no `.env`.

| Variável | Uso |
| --- | --- |
| `SGSI_BACKUP_S3_BUCKET` | Nome do bucket externo. |
| `SGSI_BACKUP_S3_PREFIXO` | Caminho exclusivo, como `sgsi/producao`. O agendador usa a pasta `automatico/` desse prefixo. |
| `AWS_DEFAULT_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Região e credenciais do S3. Para credenciais temporárias, informe também `AWS_SESSION_TOKEN`. |
| `SGSI_BACKUP_S3_ENDPOINT` | URL HTTPS de um serviço compatível com S3. Deixe em branco para o endpoint padrão da AWS. |
| `SGSI_BACKUP_S3_SSE` | Criptografia no servidor. O padrão é `AES256`. Use `aws:kms` para a chave configurada no provedor ou `bucket` para seguir a política padrão do bucket. |
| `SGSI_BACKUP_WEBHOOK_URL` | Destino HTTPS dos avisos. O payload informa evento, instalação, data, etapa, código e texto. |
| `SGSI_BACKUP_HORARIO` | Horário diário no fuso de `SGSI_TIMEZONE`. O padrão é `02:00`, em `America/Sao_Paulo`. |
| `SGSI_BACKUP_RETENCAO_LOCAL_DIAS`, `SGSI_BACKUP_RETENCAO_REMOTA_DIAS` | Dias a guardar. Os padrões são 7 no volume Docker `sgsi_backups` e 30 no destino externo. |

Suba a aplicação e o agendador no mesmo projeto Compose.

```bash
docker compose --profile backup up --build -d
docker compose logs backup
```

Na ativação, o agendador roda o último horário previsto. Se uma execução falhar, ele mantém a cópia local já validada, se houver, envia o aviso e tenta novamente em 15 minutos. O aviso aceito pelo receptor é enviado uma vez para a mesma falha diária até uma execução bem-sucedida. A retenção começa depois que a cópia externa passa na verificação e considera apenas os arquivos diários gerenciados pelo agendador. Se o bucket usa versionamento, configure também o ciclo de vida das versões antigas no provedor.

Os comandos abaixo executam ou reconferem a cópia do horário atual e consultam o estado.

```bash
docker compose exec backup python -m app.backup_automatico agora
docker compose exec backup python -m app.backup_automatico status
```

Para recuperar uma cópia externa, baixe o arquivo `sgsi-auto-AAAA-MM-DD.sgsi.zip` do caminho `<prefixo>/automatico/` pelo console ou pelo cliente do seu provedor S3. Depois use os comandos de verificação e restauração descritos acima. Guarde o `.env` separadamente. O aviso vem do serviço de backup. Para detectar indisponibilidade do servidor inteiro, monitore a chegada das cópias também fora dele.

## Testes

Requer `pytest` e `httpx` no ambiente de testes: `pip install pytest httpx`. Execute `pytest -q` na raiz do projeto. Os testes usam armazenamento temporário, sem alterar o banco de produção.

Para verificar manualmente, abra um controle como editor, salve uma resposta, volte ao catálogo e retome o rascunho. Tente concluir sem evidência, anexe um arquivo privado e confirme depois de resolver as pendências. Confira o novo status em **Relatório**. Gere uma minuta com **Incluir as respostas registradas** e confira a origem dos campos no anexo do Word.

## Limitações e medidas necessárias para uso em produção

- **Revisão independente de segurança e privacidade** antes da hospedagem na internet. Usar HTTPS com proxy confiável; configurar `COOKIE_SECURE=true`, autenticação mais forte (MFA/SSO), rotação de chaves, políticas de sessão, proteção por IP/WAF e monitoramento.
- SQLite e armazenamento local são adequados ao piloto **em uma única instância**. A rotina de backup neste README atende a essa configuração. Para operação comercial em escala, migrar para PostgreSQL com isolamento reforçado (RLS), armazenamento criptografado privado e validar a estratégia de recuperação dessa infraestrutura.
- Evidências podem conter dados pessoais ou sigilosos. Definir base legal, retenção, descarte, permissões, criptografia em repouso, antivírus e trilha de acesso alinhados à LGPD. **O MVP não inclui antivírus**, assinatura digital, fluxo de revisão em múltiplas etapas, MFA nem interpretação automática do conteúdo probatório.
- A pontuação de riscos usa uma matriz 5×5. A empresa define os critérios, avalia as evidências e informa a decisão do proprietário. O inventário integrado de ativos e os testes automatizados de eficácia estão fora do fluxo atual.
- A biblioteca traz documentos do usuário. Verifique os direitos de uso e revisão dos modelos; não os redistribua publicamente sem a autorização do titular.
- As relações de políticas e controles ajudam na navegação e **precisam de validação pelo responsável técnico**. Campos com o mesmo marcador no modelo reutilizam a mesma resposta. Confira cada ocorrência no Word quando datas, nomes ou cargos tiverem funções diferentes no documento.
- Permanecem fora do fluxo atual a assinatura eletrônica juridicamente verificada, os fluxos de aprovação avançados e os testes de continuidade automatizados.

## Referências normativas para interpretação

- ISO/IEC 27001:2022 e ISO/IEC 27001:2022/Amd 1:2024: https://www.iso.org/standard/88435.html
- A versão 2022 do Anexo A agrupa 93 controles em quatro categorias. **A base textual e os exemplos de evidência do sistema vêm da planilha anexada**, e não constituem uma reprodução autorizada da íntegra das normas ISO.

Versão **0.17.0** · [Changelog e prioridades](CHANGELOG.md)
