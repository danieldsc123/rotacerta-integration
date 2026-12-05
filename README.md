# RotaCerta

Aplicação local de consulta de entregas. O coletor lê o portal com a conta do candidato, o PostgreSQL guarda o estado atual e o histórico de cada entrega, e a API FastAPI serve a interface React.

## Executar

Requer Docker com Compose v2 e acesso ao portal. Execute os comandos na pasta que contém `compose.yaml`. Se o arquivo `.env` ainda não existir, crie-o com o comando abaixo.

```sh
test -f .env || cp .env.example .env
```

Preencha `PORTAL_USER` e `PORTAL_PASSWORD` em `.env`. O valor de exemplo de `POSTGRES_PASSWORD` serve para o banco local isolado. Se o formulário usar outros campos, ajuste os seletores. Em seguida, suba os serviços.

```sh
docker compose up -d --build
docker compose ps
docker compose logs --tail 30 -f collector
```

Abra http://localhost:8080. Use Ctrl+C para sair do acompanhamento dos logs. Os serviços continuam rodando em segundo plano. A base está em um volume persistente. A interface consulta somente a API local e continua disponível com os dados já gravados quando o portal falha.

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

## Demonstração e pontos a validar

1. Subir em base vazia e conferir que o total inicial se aproxima do portal, lembrando que ele muda durante a coleta.
2. Comparar uma entrega finalizada e suas ocorrências com o portal. Confirmar o formato do horário dos eventos e a interpretação do filtro por atualização.
3. Acompanhar uma alteração do portal até a interface e verificar que a entrega mantém uma única linha. Observar a continuidade da leitura local e a retomada do coletor ao restabelecer o acesso do coletor ao portal.
4. Explicar que a IA ajudou a implementar e que os parâmetros observados vieram do navegador. A renovação nativa, os limites efetivos e a estabilidade da paginação sob mudanças ainda precisam de validação real.

A busca opcional não está incluída. O filtro de atualização tem sobreposição para reduzir efeitos de fronteira. Uma paginação por número sobre dados que mudam não oferece garantia de um retrato consistente durante toda a carga. Uma reconciliação periódica seria a próxima melhoria caso o comportamento real mostre lacunas.

Na verificação local, a interface e a API subiram com o banco vazio. Com uma entrega fictícia, foi possível interromper a segunda página, confirmar que o registro persistiu antes do checkpoint, retomar, mudar o status e consultar a mesma entrega com o histórico pela API. No portal real, a carga inicial concluiu com 1.724 entregas conferidas e foi seguida por ciclos incrementais. Uma consulta posterior confirmou 1.731 códigos distintos e histórico em todos os registros da base, incluindo entregues, devolvidas e canceladas. A conferência visual de uma mudança de status no portal e na interface segue como parte do ensaio.

Com cerca de 1.700 entregas e uma consulta de detalhe por entrega, a pausa padrão de um segundo implica aproximadamente 30 minutos de primeira carga antes da latência do portal. A interface mostra os registros conforme chegam. Cronometre a carga real para preparar a demonstração e ajuste o intervalo somente com evidência do limite suportado.


## Teste de regressão

O teste usa um portal fictício e tabelas temporárias no PostgreSQL. Ele verifica que a interrupção da segunda página preserva entregas já gravadas, que a retomada evita baixar detalhes já atualizados e que a próxima sincronização atualiza a entrega e seu histórico sem duplicar o código. Execute na raiz do repositório após configurar o arquivo `.env`.

```sh
docker compose -p rotacerta-teste up -d --wait db
docker compose -p rotacerta-teste run --rm --build --no-deps \
  -e TEST_DATABASE_URL=postgresql://rotacerta@db/rotacerta \
  -e PYTHONPATH=/app -v "$PWD/backend/tests:/tests:ro" \
  collector python /tests/test_collector.py -v
docker compose -p rotacerta-teste down
```

## Roteiro para a defesa

- **Por que separar coletor e API?** O coletor depende do portal. A API depende só da base local, então uma falha do parceiro pausa a atualização e a consulta continua disponível.
- **Por que guardar o histórico junto da entrega?** A interface lê o histórico inteiro de uma entrega. Gravar a versão e suas ocorrências em uma operação evita mostrar uma versão com o histórico da anterior.
- **Quando o checkpoint avança?** Depois que todas as páginas do ciclo foram processadas. Se a coleta falhar no meio, as entregas já gravadas ficam disponíveis e o próximo ciclo repassa o período sem duplicar registros.
- **Qual é a principal limitação?** A listagem numerada pode mudar durante a leitura. A sobreposição temporal e a chave única ajudam a recuperar mudanças concorrentes. Uma reconciliação periódica aumentaria a cobertura caso o portal passe a reordenar ou retirar registros durante a paginação.
