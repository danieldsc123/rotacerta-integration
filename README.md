# RotaCerta

Aplicação local que mantém uma cópia das entregas da empresa e do histórico de ocorrências do portal RotaCerta. A tela publica os resumos conforme a coleta avança, oferece filtro por status e permite ir direto a qualquer página. Abrir uma entrega dá prioridade ao seu detalhe, enquanto o coletor continua preenchendo o restante da base.

[Iniciar](#iniciar) · [Arquitetura e sincronização](#arquitetura-e-sincronização) · [API local](#api-local) · [Operação](#operação) · [Testes e demonstração](#testes-e-demonstração)

## Iniciar

Você precisa de Docker com Docker Compose v2 e de uma conta autorizada no portal. Execute os comandos a partir da pasta que contém `compose.yaml`.

**1. Configure o acesso na primeira execução.**

```sh
test -f .env || cp .env.example .env
```

Preencha `PORTAL_USER` e `PORTAL_PASSWORD` no `.env` com seu login do portal. O valor de exemplo de `POSTGRES_PASSWORD` é para o banco local. Use o mesmo valor ao reutilizar um volume já inicializado. O `.env` fica fora do Git. Mantenha nele as credenciais locais e evite incluir tokens, cookies ou dados de entregas em commits e capturas.

**2. Inicie a aplicação.**

```sh
./rotacerta
```

Abra [localhost:8080](http://localhost:8080). O comando compila as imagens, sobe os serviços e acompanha os logs do coletor. Ctrl+C encerra o acompanhamento e os serviços continuam em segundo plano. Se o `.env` estiver ausente ao rodar o script, ele cria o arquivo de exemplo e pede que você configure o acesso antes de continuar.

<details>
<summary>Executar pelo PowerShell</summary>

O script funciona no Git Bash. No PowerShell, use os comandos equivalentes.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Preencha as credenciais no .env antes de continuar.
docker compose up -d --build --wait
docker compose ps
docker compose logs --tail 30 -f collector
```

</details>

### Configuração

| Variável | Valor padrão ou exemplo | Função |
| --- | --- | --- |
| `PORTAL_USER`, `PORTAL_PASSWORD` | Preenchimento obrigatório | Credenciais usadas pelo coletor. |
| `POSTGRES_PASSWORD` | `local-development` no exemplo | Senha do banco local usado pela API e pelo coletor. |
| `PORTAL_URL`, `PORTAL_LOGIN_PATH` | Host do RotaCerta, `/` | Endereço base e caminho inicial do fluxo de login. |
| `PORTAL_USER_SELECTOR`, `PORTAL_PASSWORD_SELECTOR`, `PORTAL_SUBMIT_SELECTOR` | Valores em [`.env.example`](.env.example) | Seletores do formulário de login. |
| `PORTAL_ZONE` | `America/Sao_Paulo` | Fuso usado para formatar o corte do filtro incremental. |
| `PORTAL_EVENT_DATE_FIELD` | Vazio | Campo com a data da ocorrência. Sem valor configurado, o coletor procura um único timestamp ISO em cada ocorrência. |
| `SYNC_INTERVAL` | `60` segundos | Espera após um ciclo de listagem bem-sucedido até o próximo. A fila de detalhes continua sendo atendida nesse intervalo. |
| `REQUEST_INTERVAL` | `1` segundo | Espaçamento mínimo entre as requisições de consulta ao portal. |

Para aplicar mudanças de configuração do portal, recrie o coletor com `docker compose up -d --no-deps --force-recreate collector`.

## Arquitetura e sincronização

![Fluxograma da coleta e da consulta local](docs/fluxograma-rotacerta.svg)

| Serviço | Responsabilidade |
| --- | --- |
| `collector` | Python e Playwright iniciam a sessão pelo formulário do portal. O coletor consulta páginas, confirma versões e processa a fila de detalhes. |
| `db` | PostgreSQL mantém uma linha por código de rastreio, com resumo, detalhe, histórico e estado da fila. O checkpoint fica em uma tabela separada. |
| `api` | FastAPI lê o PostgreSQL e registra a prioridade solicitada pelo usuário. |
| `web` | Nginx serve React, TypeScript e Tailwind CSS e encaminha `/api/` para o FastAPI. |

A interface usa a API local. O navegador continua podendo consultar dados salvos se o portal cair, desde que a API e o banco locais estejam disponíveis. O Compose publica apenas a interface em `127.0.0.1:8080`.

### Carga inicial, atualizações e prioridade

1. **Carga inicial.** O coletor percorre a listagem sem filtro por status, incluindo entregas finalizadas. Cada página grava seus resumos em uma transação e torna a lista consultável enquanto os detalhes continuam pendentes.
2. **Detalhes em segundo plano.** O coletor preenche o detalhe e o histórico de todos os registros, inclusive os que ninguém abriu. Ao clicar, a interface promove uma pendência existente. O coletor verifica as prioridades entre páginas e durante o intervalo entre ciclos, com turnos para a fila normal. Cliques repetidos no mesmo código usam a mesma pendência.
3. **Atualização incremental.** Depois da carga inicial, o coletor usa `atualizado_desde` com três minutos de sobreposição. O checkpoint só avança depois de percorrer todas as páginas e gravar os resumos e as pendências. A chave única e a comparação de versões evitam duplicatas e sobrescrita por dados mais antigos.
4. **Respostas parciais e falhas.** Um detalhe incompleto ou indisponível volta à fila com espera progressiva. A interface avisa quando o detalhe anterior está em atualização. Se ainda faltar o nome do destinatário, a lista mostra o último nome salvo ou **Em coleta**. As consultas reutilizam a mesma sessão, respeitam `Retry-After` quando o portal o informa em respostas tratadas como transitórias e tentam refazer o login uma vez por consulta após um `401`.

As rotinas de persistência usam o mesmo volume entre reinícios. O esquema inicial é criado por [`schema.sql`](backend/schema.sql). As migrações da fila e do monitoramento rodam na inicialização dos serviços e preservam os registros e o checkpoint existentes. Uma trava consultiva do PostgreSQL evita coletores concorrentes na mesma base.

### Como o portal foi investigado

Usei a aba Network do Chrome durante a navegação normal com a conta do candidato.

| Ação observada | Resultado utilizado |
| --- | --- |
| Abrir a tela Entregas e avançar uma página | `GET /api/_/v2/entregas` aceitou `pagina`, `por_pagina=20` e `ordenar=-criado_em`. A resposta incluía `itens`, `pagina`, `por_pagina`, `total` e `total_paginas`. |
| Aplicar **Atualizadas desde** | O navegador enviou `atualizado_desde` em formato `AAAA-MM-DDTHH:MM`, sem offset. |
| Abrir uma entrega | `GET /api/_/v2/entregas/<codigo>` trouxe o detalhe e o array `ocorrencias`. |
| Usar o portal durante a expiração da sessão | Observei autenticação Bearer, uma resposta `401`, uma chamada de renovação e a consulta repetida com sucesso. O coletor obtém a sessão pelo formulário e guarda a autorização em memória. |
| Observar os cabeçalhos de resposta | Uma resposta informou limite `40`, saldo `39` e reset `2`. A janela e a unidade desses valores seguem sem confirmação. |

## API local

Use `http://localhost:8080` como endereço base. Os caminhos desta tabela são da aplicação local.

| Rota | Comportamento |
| --- | --- |
| `GET /api/status` | Retorna `banco`, `portal` e `ultimo_sucesso`. O estado do portal reflete a última verificação do coletor e pode ficar sem sinal se ela expirar. |
| `GET /api/entregas?pagina=1&status=entregue` | Retorna até 20 resumos com contagem, total de páginas e opções de status. O filtro é opcional e recebe o status bruto. A ordenação usa atualização decrescente e código de rastreio para desempate. |
| `GET /api/entregas/{codigo}` | Retorna `200` com o detalhe pronto, `202` com `estado: "pendente"` e o último detalhe disponível, ou `404` para código desconhecido. |
| `POST /api/entregas/{codigo}/prioridade` | Promove o detalhe pendente e retorna `202`. Retorna `204` quando o detalhe já está atualizado e `404` para código desconhecido. |

```sh
curl -fsS http://localhost:8080/api/status
curl -fsS 'http://localhost:8080/api/entregas?pagina=1&status=entregue'
```

## Operação

| Ação | Comando |
| --- | --- |
| Conferir contêineres | `docker compose ps` |
| Acompanhar a coleta | `docker compose logs --tail 30 -f collector` |
| Ver logs da API e do banco | `docker compose logs --tail 40 api db` |
| Parar a aplicação | `docker compose stop` |
| Remover os contêineres e manter os dados | `docker compose down` |

No painel **Status das conexões**, a API e o PostgreSQL têm indicadores próprios. **Em nova tentativa** sinaliza falha na listagem do portal. **Sem verificação recente** indica que o último sinal do coletor expirou. O painel consulta a API local a cada dez segundos quando a consulta é bem-sucedida.

Nos logs, `Página X de Y publicada` indica que os resumos da página já foram gravados. `Ciclo de listagem concluído` informa quantos detalhes ainda estão pendentes. Respostas `429` e `5xx` podem atrasar a coleta. Se os avisos continuarem sem avanço nas páginas, confira o estado do portal, a conexão e os logs. Para falhas de login, confira as credenciais, a validade do acesso e os seletores no `.env`.

## Testes e demonstração

```sh
./rotacerta test     # roda os testes isolados
./rotacerta --test   # roda os testes e sobe a aplicação se eles passarem
```

Os testes de integração usam PostgreSQL temporário e um portal fictício. Cobrem publicação antecipada da lista, prioridade no detalhe, falha durante a paginação, retomada sem duplicatas, inserção concorrente no portal e recuperação de um detalhe sem nome, preservando o histórico já salvo.

### Ensaio com base vazia

Use um projeto Compose diferente para preservar o ambiente habitual. Antes de iniciar o segundo coletor, pause o original se ele estiver rodando com a mesma conta.

```sh
ensaio="rotacerta-ensaio-$(date +%Y%m%d-%H%M%S)"
docker compose -p "$ensaio" build collector api web
docker compose -p "$ensaio" up -d --wait db api
docker compose -p "$ensaio" run -d --name "$ensaio-web" --no-deps -p 127.0.0.1:8081:80 web
curl -fsS --retry 5 --retry-all-errors http://localhost:8081/api/entregas
# Se o coletor habitual estiver ativo, pause-o antes da próxima etapa.
docker compose stop collector
docker compose -p "$ensaio" up -d --no-deps collector
docker compose -p "$ensaio" logs --tail 30 -f collector
```

1. Confirme `total: 0` antes de iniciar a coleta. Abra [localhost:8081](http://localhost:8081) e mostre os resumos aparecendo.
2. Abra um detalhe pendente. Mostre o estado de espera e, quando ficar disponível, compare status e ocorrências com o portal.
3. Confira um ciclo incremental nos logs e use o campo **Ir para página** para mostrar a navegação.
4. Quando terminar, encerre o acompanhamento com Ctrl+C, remova o contêiner web do ensaio com `docker rm -f "$ensaio-web"` e execute `docker compose -p "$ensaio" down`. Se o coletor habitual estava ativo, retome-o com `docker compose start collector`.

### Evidências e limitações

- **Versão com fila.** O teste em navegador confirmou que um resumo aparece antes do detalhe e que o clique antecipa a coleta do histórico. Em execução real, o coletor recuperou 46 nomes ausentes sem perder os históricos salvos. A paginação foi verificada no Chromium com um salto direto à página 100.
- **Ensaios anteriores.** A carga real anterior à fila concluiu com 1.724 entregas conferidas. Em um teste de desconexão do coletor, a API local devolveu um detalhe já gravado com cinco ocorrências, e a coleta voltou a consultar o portal após a reconexão.
- **Desempenho.** Com 2.450 entregas e páginas de 20 itens, são cerca de 123 chamadas para enumerar os resumos. A carga de detalhes ainda faz consultas individuais. O tempo da carga completa nesta versão e a latência entre uma mudança real no portal e sua exibição na tela ainda precisam de medição.
- **Consistência da origem.** A paginação remota é numérica e o total pode variar durante a leitura. A sobreposição e a chave única ajudam a recuperar mudanças no corte. Uma reconciliação periódica poderia aumentar a cobertura. A interpretação de fuso de `atualizado_desde` no servidor e a janela efetiva do rate limit ainda precisam de validação adicional.

## Onde está o código

| Caminho | Conteúdo |
| --- | --- |
| [`backend/collector.py`](backend/collector.py) | Paginação, checkpoint, fila e gravação das entregas. |
| [`backend/portal.py`](backend/portal.py) | Sessão, requisições e intervalo de espera. |
| [`backend/api.py`](backend/api.py) | Rotas de listagem, detalhes, prioridade e status. |
| [`backend/storage.py`](backend/storage.py) | Conexão, migração e persistência da saúde do portal. |
| [`frontend/src/`](frontend/src/) | Interface, componentes e atualização periódica. |
| [`compose.yaml`](compose.yaml) · [`compose.test.yaml`](compose.test.yaml) | Ambiente local e ambiente isolado de testes. |
