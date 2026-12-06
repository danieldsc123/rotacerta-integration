# RotaCerta

Aplicação local de consulta de entregas. O coletor lê o portal com a conta do candidato, o PostgreSQL guarda o estado atual e o histórico de cada entrega, e a API FastAPI serve a interface React.

## Executar

Requer Docker com Compose v2 e acesso ao portal. Na raiz do repositório, execute:

```sh
./rotacerta
```

Se o `.env` estiver ausente, o comando cria uma cópia do exemplo. Preencha `PORTAL_USER` e `PORTAL_PASSWORD` no arquivo e rode o comando novamente. Se você estiver em outra pasta, pode chamar o script pelo caminho completo.

O comando compila e sobe os serviços em segundo plano, mostra o estado dos contêineres e acompanha os logs do coletor. Abra http://localhost:8080. Use Ctrl+C para sair dos logs. Os serviços continuam rodando, e a base é mantida em um volume persistente.

Para executar os testes antes de iniciar a aplicação, use `./rotacerta --test`.

No Windows, execute o script no Git Bash. No PowerShell, com o `.env` preenchido, use:

```powershell
docker compose up -d --build --wait
docker compose logs --tail 30 -f collector
```

Para ensaiar com uma base separada no PowerShell, use um projeto novo e a porta 8081. Execute os comandos na mesma sessão.

```powershell
$ensaio = 'rotacerta-ensaio-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
docker compose build collector api web
docker compose -p $ensaio up -d --wait db api
docker compose -p $ensaio run -d --no-deps -p 127.0.0.1:8081:80 web
(Invoke-RestMethod http://127.0.0.1:8081/api/entregas).total
docker compose stop collector
docker compose -p $ensaio up -d --no-deps collector
docker compose -p $ensaio logs --tail 30 -f collector
```

Confira a contagem zero antes de iniciar a coleta. Ao terminar, feche os logs com Ctrl+C e execute `docker compose -p $ensaio down`. Se o coletor original estava rodando, retome com `docker compose start collector`. O volume do ensaio fica disponível para conferência posterior.

## Investigação do portal

As observações vieram do Network do Chrome durante navegação normal com a conta do candidato.

- O Painel consultou `GET /api/_/v2/entregas` com `ordenar=-atualizado_em` e `por_pagina=8`. A tela Entregas usou `pagina=1`, `por_pagina=20` e `ordenar=-criado_em`. Ao avançar, a resposta retornou `pagina: 2`. O JSON traz `itens`, `pagina`, `por_pagina`, `total` e `total_paginas`. O total mudou entre as capturas.
- O filtro Atualizadas desde enviou `atualizado_desde=2026-12-04T06:47`. O filtro reiniciou a paginação e manteve a ordenação por criação. O horário sai do navegador sem offset. Os timestamps de entrega observados têm offset `-03:00`. A interpretação do filtro em horário de Brasília é uma hipótese configurável em `PORTAL_ZONE`.
- `GET /api/_/v2/entregas/<codigo>` retornou os dados da entrega e o array `ocorrencias` no mesmo JSON. Na amostra, os cinco eventos exibidos na interface estavam nesse array. O nome do campo de horário do evento ainda não foi observado. O coletor aceita `PORTAL_EVENT_DATE_FIELD` e, na configuração padrão, identifica o horário quando há exatamente um valor ISO de data e hora no objeto.
- O navegador enviou autenticação Bearer e apresentou a sequência listagem HTTP 401, renovação HTTP 200 e listagem HTTP 200. O coletor obtém a sessão pelo formulário normal no Chromium, guarda o token em memória e repete o login uma vez após 401. Os seletores padrão foram confirmados no login real e a primeira carga foi iniciada.
- Uma resposta enviou `x-ratelimit-limit: 40`, `x-ratelimit-remaining: 39` e `x-ratelimit-reset: 2`. A duração e a unidade da janela não foram verificadas. O cliente usa uma requisição por vez, espaça chamadas e respeita `Retry-After` em 429 e 503 quando presente.

## Decisões

- O código de rastreio é a chave do PostgreSQL. O coletor grava o detalhe e o histórico em uma única operação e mantém a versão mais recente. A API entrega o status original, com formatação de apresentação no React.
- A carga inicial percorre a lista sem filtro de status. A sincronização seguinte volta ao início da carga com uma margem de três minutos para revisitar mudanças concorrentes. Os ciclos posteriores usam o mesmo filtro com sobreposição. O checkpoint só avança depois de um ciclo completo e é limitado à hora de início do ciclo.
- Cada entrega já gravada fica disponível se o ciclo for interrompido. Em caso de timeout, HTTP 429 ou erros transitórios 5xx, o coletor repete a mesma consulta com espera crescente ou conforme o Retry-After. Se esgotar as tentativas, o próximo ciclo usa o último checkpoint. Se a listagem informar o timestamp de atualização, detalhes cuja versão já está salva são reaproveitados. Uma trava consultiva evita dois coletores simultâneos na mesma base.
- A API local pagina de forma determinística e a interface fornece filtro por status, detalhe, ocorrências e atualização periódica. Credenciais e sessões ficam fora do Git. O banco e a API só são acessados na rede interna do Compose.

## Validação e limitações

A interpretação do fuso do filtro incremental, o limite efetivo de requisições e a estabilidade da paginação sob mudanças ainda precisam de validação adicional. A latência de uma mudança de status real até a interface ainda não foi medida.

A busca opcional não está incluída. O filtro de atualização tem sobreposição para reduzir efeitos de fronteira. Uma paginação por número sobre dados que mudam não oferece garantia de um retrato consistente durante toda a carga. Uma reconciliação periódica seria a próxima melhoria caso o comportamento real mostre lacunas.

Na verificação local, a interface e a API subiram com o banco vazio. Com uma entrega fictícia, foi possível interromper a segunda página, confirmar que o registro persistiu antes do checkpoint, retomar, mudar o status e consultar a mesma entrega com o histórico pela API. No portal real, a carga inicial concluiu com 1.724 entregas conferidas e foi seguida por ciclos incrementais. Uma consulta posterior confirmou 1.731 códigos distintos e histórico em todos os registros da base, incluindo entregues, devolvidas e canceladas.

No ensaio de 6 de dezembro, a API começou com zero entregas e apresentou a primeira em menos de cinco segundos. Uma entrega finalizada apresentou os mesmos campos e as mesmas cinco ocorrências do portal, incluindo os horários. A coleta registrou respostas 500, 502 e 503 e avançou após novas tentativas.

Ao comparar a base anterior com a base do ensaio, encontramos uma entrega que passou de `aguardando_coleta` para `coletada`. Para o mesmo código, o detalhe e o histórico da nova base coincidiram com a resposta atual do portal. Essa comparação usa duas capturas e não mede a latência da atualização incremental.

O primeiro ciclo do ensaio foi interrompido por HTTP 401 após 22 páginas e 92 novas tentativas. O ciclo seguinte reaproveitou os detalhes já persistidos e avançou além da página 22. Aos 20 minutos de ensaio, a carga completa ainda estava em andamento.

Em um teste controlado, desconectamos temporariamente a rede do contêiner do coletor de ensaio. Durante a falha, a API local devolveu o status e as cinco ocorrências da entrega já salva. O coletor registrou a falha de rede e repetiu a consulta após a reconexão.

Com cerca de 2.450 entregas, o intervalo padrão de um segundo por requisição implica mais de 40 minutos para a carga inicial, antes da latência e das novas tentativas. A interface permite consultar os registros já gravados durante a primeira carga.


## Acompanhar a coleta

O resumo de cada ciclo informa duração, páginas conferidas, detalhes solicitados e reaproveitados e novas tentativas de consulta. O resumo aparece também em ciclos interrompidos. A linha de conclusão traz o horário UTC do último ciclo bem-sucedido nos logs. O cliente HTTP do portal fica em `backend/portal.py` e o fluxo de sincronização em `backend/collector.py`.

## Teste de regressão

O teste simula uma interrupção no portal e verifica a retomada, a atualização do histórico e a ausência de duplicatas. Outro teste simula uma entrega inserida no início da listagem durante a carga e verifica se ela chega no ciclo incremental. Os testes rodam em um PostgreSQL temporário, sem usar a base da aplicação ou as credenciais do RotaCerta.

```sh
./rotacerta test
```
