# RotaCerta

Aplicação local para consultar entregas e seus históricos. Ela sincroniza os dados do portal RotaCerta com uma base própria, para que a empresa possa consultar as informações já coletadas durante uma falha no portal.

[Começar](#começar) · [Ensaio para a defesa](#ensaio-para-a-defesa) · [Como funciona](#como-funciona) · [Testes e limitações](#testes-e-limitações)

## Começar

Você precisa do **Docker com Compose v2** e de uma conta autorizada no portal. Abra o terminal na pasta que contém `compose.yaml`. No Windows, use Git Bash.

**Na primeira vez**, crie o arquivo local de configuração e preencha `PORTAL_USER` e `PORTAL_PASSWORD` com as credenciais do portal.

```sh
test -f .env || cp .env.example .env
```

Depois, escolha o comando conforme o que você quer fazer.

| Quero… | Comando | Resultado |
| --- | --- | --- |
| Usar a aplicação | `./rotacerta` | Sobe os serviços e abre os logs. A tela fica em [localhost:8080](http://localhost:8080). |
| Ensaiar a defesa | `./rotacerta ensaio` | Cria uma base separada e vazia. A tela do ensaio fica em [localhost:8081](http://localhost:8081). |
| Rodar só os testes | `./rotacerta test` | Executa os testes com PostgreSQL temporário e um portal fictício. |
| Testar e depois iniciar | `./rotacerta --test` | Sobe a aplicação na porta `8080` após os testes passarem. |

No modo normal, **Ctrl+C** encerra o acompanhamento dos logs. Para parar os serviços, use `docker compose stop`. O volume do PostgreSQL guarda os dados entre execuções.

## Ensaio para a defesa

```sh
./rotacerta ensaio
```

1. Ao ver **Base vazia confirmada**, abra [localhost:8081](http://localhost:8081) e mostre a tela com **0 entregas**.
2. Pressione **Enter**. O script pausa o coletor principal se ele estiver ativo, inicia a coleta do ensaio e abre os logs.
3. Mostre os resumos aparecendo e abra uma entrega com detalhe pendente. Quando o histórico carregar, compare-o com o portal. Depois, mostre um ciclo incremental nos logs.
4. Pressione **Ctrl+C** para encerrar os contêineres do ensaio. O script retoma o coletor principal se ele estava ativo. O volume do ensaio é separado da base principal e permanece disponível para conferência.

Se a porta `8081` estiver em uso, rode `ROTACERTA_ENSAIO_PORTA=8082 ./rotacerta ensaio` e abra o endereço exibido no terminal.

## Como funciona

No cenário do desafio, a empresa consulta no portal o status das entregas, as notas fiscais, os destinatários, as previsões e as ocorrências. O desafio técnico é integrar esse sistema externo, que carece de uma API pública documentada, e manter uma base local atualizada sem duplicatas.

```text
Portal RotaCerta → Coletor Python → PostgreSQL → FastAPI → Interface React
```

O **Playwright** abre o formulário de login do portal. O **Nginx** serve a interface React com TypeScript e Tailwind CSS e encaminha as chamadas `/api/` ao FastAPI. O **Docker Compose** publica a interface em `127.0.0.1:8080`. [Fluxograma da aplicação](docs/fluxograma-rotacerta.svg)

| Decisão | Por que foi tomada |
| --- | --- |
| Gravar o resumo antes do detalhe | A lista fica disponível assim que a página chega, enquanto o coletor busca os históricos em segundo plano. O clique dá prioridade a uma entrega pendente. |
| Manter uma linha por código de rastreio | O PostgreSQL evita duplicatas e a comparação de datas protege a versão mais recente. |
| Guardar o checkpoint após percorrer todas as páginas | O coletor pode repetir um ciclo interrompido. Depois da carga inicial, ele busca atualizações com uma sobreposição de três minutos. |
| Servir a interface pelo banco local | A equipe pode consultar as entregas já gravadas durante uma falha no portal. Os detalhes pendentes aguardam novas tentativas no banco. |

### O que observamos no portal

Usei a aba **Network** do Chrome com a conta do candidato. Ao abrir e paginar a lista, observei `GET /api/_/v2/entregas` com `pagina`, `por_pagina` e `ordenar`. O filtro **Atualizadas desde** enviava `atualizado_desde` sem offset. Ao abrir uma entrega, o detalhe trazia o array `ocorrencias`. A expiração da sessão gerava HTTP `401` e uma renovação no navegador.

O coletor guarda a sessão em memória e tenta refazer o login após um `401`. Usa uma sessão e espaça as consultas. Diante de falhas transitórias, aumenta a espera, respeita `Retry-After` quando informado e mantém os dados já coletados disponíveis. A duração da janela de limite do portal ainda precisa de confirmação.

## Operação

Na tela, **Status das conexões** mostra a API local, o PostgreSQL e a última verificação do coletor com o portal. Nos logs, `Página X de Y publicada` indica que os resumos chegaram à base, e `Ciclo de listagem concluído` informa quantos detalhes ainda estão pendentes.

| Preciso… | Comando |
| --- | --- |
| Ver os serviços | `docker compose ps` |
| Voltar a acompanhar os logs | `docker compose logs --tail 30 -f collector` |
| Aplicar uma mudança de intervalo ou configuração do portal | `docker compose up -d --no-deps --force-recreate collector` |

<details>
<summary>Configuração e rotas da API local</summary>

- `POSTGRES_PASSWORD` é a senha do banco local. Use o mesmo valor ao reaproveitar um volume existente. O `.env` fica fora do Git. Consulte as opções disponíveis no [`.env.example`](.env.example).
- `SYNC_INTERVAL` define a pausa entre ciclos de listagem e tem padrão de 60 segundos. `REQUEST_INTERVAL` define a pausa mínima entre consultas ao portal e tem padrão de 1 segundo.
- `PORTAL_ZONE` formata o corte do filtro incremental. `PORTAL_EVENT_DATE_FIELD` permite indicar explicitamente o campo de data das ocorrências quando houver mais de um candidato.

| Rota | O que retorna ou faz |
| --- | --- |
| `GET /api/status` | Estado do banco, do portal e horário da última consulta bem-sucedida. |
| `GET /api/entregas?pagina=1&status=entregue` | Até 20 resumos por página. O filtro de status é opcional. |
| `GET /api/entregas/{codigo}` | Detalhe pronto com `200`, pendente com `202` ou código desconhecido com `404`. |
| `POST /api/entregas/{codigo}/prioridade` | Promove o detalhe pendente. Retorna `202` se promovido, `204` se já atualizado ou `404` se o código for desconhecido. |

</details>

## Testes e limitações

- **Testes automatizados.** `./rotacerta test` verifica a publicação antecipada da lista, a prioridade no processamento, a retomada sem duplicatas, inserções durante a paginação e a recuperação de detalhes incompletos. Os testes usam uma base temporária e um portal fictício.
- **Verificação real.** Em uma auditoria, o portal e a base local tinham 3.015 entregas. Os campos e as ocorrências coincidiram nas quatro entregas comparadas. O ensaio também confirmou a tela saindo de zero e a retomada do coletor principal ao encerrar.
- **Limitações.** A paginação do portal pode mudar durante a leitura. Uma reconciliação periódica ajudaria a verificar a cobertura. A latência entre uma mudança real e sua exibição na tela e o tempo total da carga inicial ainda precisam de medição. A busca por código, nota fiscal ou destinatário fica como melhoria.

Código principal em [`backend/collector.py`](backend/collector.py), [`backend/portal.py`](backend/portal.py), [`backend/api.py`](backend/api.py) e [`frontend/src/`](frontend/src/).
