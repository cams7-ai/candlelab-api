# CandleLab API 0.5.0

[Uso dos candles auxiliares e gráfico secundário](docs/candles_auxiliares.md).

[Organização e manutenção do código](docs/manutencao_codigo.md).

Referência histórica: [fechamento das pendências 0.4.0](docs/fechamento_pendencias_v0.4.0.md).

Cobertura de referência da 0.4.0: [entrega consolidada](docs/entrega_consolidada_v0.4.0.md) — **126 cálculos canônicos, 16 aliases de indicadores, 56 estratégias/componentes canônicos e oito aliases de estratégias**, suporte às 127 fichas e executores das 23 estratégias; consenso real de analistas depende de fonte externa.

Versão atual: **0.5.0**. [histórico de análise independente e validação da expansão](docs/geometria_causal_v0.4.0.md).

A versão **0.5.0** inclui gestão de candles secundários, gráficos com controles
compartilhados e processamento opcional no intervalo secundário, com filtros e snapshot
por processamento. Consulte o [guia atual](../candlelab-docs/docs/candles_auxiliares.md)
e as [evidências de validação](../candlelab-docs/docs/validacao_candles_auxiliares.md).
Não exige migração obrigatória do banco nem reescrita de resultados antigos. Os documentos
e contratos versionados conservam seus identificadores e referências históricos.

Documentação revisada em **26/11/2026**. As seções identificadas como histórico
registram o estado de cada entrega; suas contagens e validações são referentes
àquela etapa. Para o estado atual, consulte os relatórios de entrega e fechamento acima.

O frontend também exporta [painéis PDF de análises independentes](../candlelab-web/docs/), usando os endpoints existentes.


Backend local e monousuário para importar candles Binance Spot e executar backtests
reproduzíveis com carteiras independentes. Python 3.11+, FastAPI/Pydantic, PyMongo e
redis-py. Nenhuma credencial Binance é necessária. Todas as operações são simuladas.
O frontend CandleLab Web é independente; o contrato HTTP é `/api/v1`.

## Iniciar

```bash
cp .env.example .env
docker compose up --build
```

API: <http://localhost:8000>, Swagger: <http://localhost:8000/docs>, contrato:
<http://localhost:8000/openapi.json>. `GET /health` verifica MongoDB. A porta pode ser
alterada com `API_PORT`. API, MongoDB e Redis publicam suas portas em todas as
interfaces IPv4 por padrão (`DOCKER_BIND_IP=0.0.0.0`). O volume
`mongo_data` preserva datasets, sessões, tarefas e resultados após reinícios.
`docker compose down` preserva esse volume; `down -v` apaga os dados.

O Compose inicia API, worker, MongoDB, Redis de cache e Redis de notificações
com versões fixadas e health checks. A falha dos Redis não impede upload ou
execução: o MongoDB preserva tarefas, posse e resultados.
O worker verifica MongoDB no health check e renova a posse das tarefas em andamento.
O endpoint Binance é a única operação da aplicação que consulta serviços externos.

### Iniciar os serviços individualmente

Para iniciar somente MongoDB e Redis em segundo plano, sem subir a API ou o worker:

```bash
cp .env.example .env # Apenas na primeira configuração; preserve um .env existente.
docker compose up -d mongo
docker compose up -d redis redis-queue
```

Quando quiser iniciar a aplicação, construa a imagem e suba cada serviço separadamente:

```bash
docker compose build api
docker compose up -d api
docker compose up -d worker
```

API e worker compartilham a mesma imagem. O Compose também inicia as dependências
necessárias caso ainda estejam paradas. Para acompanhar ou parar um serviço:

```bash
docker compose logs -f api
docker compose stop api
docker compose stop worker
docker compose stop mongo redis redis-queue
```

### Conexões pelo host ou por outra máquina

As portas publicadas podem ser configuradas no `.env` com `API_PORT` (8000),
`MONGO_PORT` (27017), `REDIS_PORT` (6379) e `QUEUE_REDIS_PORT` (6380). Use `localhost` na própria máquina
ou o IP do host Docker para acessar de outra máquina:

| Serviço | Endereço externo padrão |
| --- | --- |
| API | `http://IP_DO_HOST:8000` |
| MongoDB / Compass | `mongodb://IP_DO_HOST:27017/candlelab` |
| Redis de cache | `redis://IP_DO_HOST:6379/0` |
| Redis de notificações | `redis://IP_DO_HOST:6380/0` |

MongoDB e Redis não exigem usuário, senha ou TLS nessa configuração. O Redis
aceita conexões externas com `--protected-mode no`. Restrinja o acesso dessas
portas à rede confiável no firewall. Para limitar todas as portas à própria
máquina, configure `DOCKER_BIND_IP=127.0.0.1`.

Após alterar as portas ou o endereço de publicação, aplique a configuração:

```bash
docker compose up -d api worker mongo redis redis-queue
```

O worker não possui porta de atendimento. API e worker continuam usando os nomes
internos `mongo:27017`, `redis:6379` e `redis-queue:6379`, independentemente
das portas publicadas.
Para um frontend em outra máquina, inclua sua origem em `CANDLELAB_CORS_ORIGINS`.

### Notificações de tarefas e múltiplos workers

Backtests, análises e cada execução de um lote trimestral enviam uma notificação
à lista Redis depois de persistir a tarefa no MongoDB. Workers ociosos aguardam
com `BLPOP`; cada worker continua obtendo a posse atomicamente no MongoDB,
com renovação de lease e isolamento de tentativas. Avisos duplicados ou antigos
não provocam reexecução de tarefas concluídas. O worker drena as tarefas disponíveis
antes de voltar a aguardar notificações.

A fila contém apenas avisos, limitados aos 1.000 mais recentes por banco MongoDB.
Tarefas sem aviso, incluindo leases expirados, são recuperadas por uma conferência
no MongoDB a cada `CANDLELAB_QUEUE_RECONCILE_SECONDS` (10 segundos por padrão).
Se o Redis da fila falhar, o worker volta a consultar o MongoDB com o intervalo
`CANDLELAB_POLL_SECONDS` (1 segundo por padrão). Nenhuma tarefa depende de um aviso
para continuar disponível.

O serviço `redis-queue` é separado do cache: usa AOF com `appendfsync everysec`,
volume `redis_queue_data`, limite de 128 MB e política `noeviction`. O cache mantém
LRU e pode descartar chaves. Perda de avisos, inclusive no último segundo antes
de uma falha do Redis, é coberta pela recuperação periódica no MongoDB.

Para aplicar a atualização com Docker e iniciar dois processos workers:

```bash
docker compose up -d --build --scale worker=2 api worker redis redis-queue
```

Ajuste a quantidade conforme CPU e memória disponíveis. O paralelismo beneficia
execuções independentes; uma execução individual continua em um único worker.
Uploads e aquisição Binance mantêm o fluxo HTTP existente.

Para API e worker executados pelo `uv`, inicie as dependências com
`docker compose up -d mongo redis redis-queue`. Use no `.env`:

```dotenv
CANDLELAB_QUEUE_REDIS_URL=redis://localhost:6380/0
CANDLELAB_QUEUE_RECONCILE_SECONDS=10
```

Se alterar `QUEUE_REDIS_PORT`, ajuste também essa URL para os processos no host.
API e workers devem usar a mesma URL e `CANDLELAB_MONGO_DATABASE`. Para desativar
as notificações e usar somente polling, configure `CANDLELAB_QUEUE_REDIS_URL=`
nesses processos. Reinicie API e workers após atualizar o código/configuração.
`docker compose down` preserva o volume da fila; `down -v` também o remove.

## Desenvolvimento

Com [uv](https://docs.astral.sh/uv/) instalado:

```bash
uv sync --frozen --python 3.12
uv run uvicorn candlelab.api:app --reload --port 8000
# Em outro terminal, com MongoDB disponível:
uv run python -m candlelab.worker
uv run pytest -m 'not integration' -q
uv run ruff check candlelab tests scripts
uv run ruff format --check candlelab tests scripts
```

`uv.lock` trava desenvolvimento e produção. `requirements.lock` exporta produção
com hashes, usados pelo Docker. Para atualizar intencionalmente:

```bash
uv lock
uv export --frozen --no-dev --no-emit-project --format requirements-txt --output-file requirements.lock
```

Configuração: `.env.example`, prefixo `CANDLELAB_`. Listas usam JSON. Para outros
pares Spot cotados em USDT, configure `CANDLELAB_INSTRUMENTS` com `symbol`,
`base_asset`, `quote_asset: "USDT"`, `intervals`, `quantity_step` e `version`.
`1m`, `5m` e `1h` são os intervalos fixos suportados. O passo é uma hipótese do simulador,
sem afirmar equivalência com os filtros atuais da exchange. A execução guarda o
passo e sua versão; alterações posteriores no catálogo não mudam tarefas criadas.
Origens permitidas pelo navegador estão em `CANDLELAB_CORS_ORIGINS`.

### Logs de execução

O comando `uv run python -m candlelab.worker` exibe logs no terminal, com data/hora,
nível e contexto `[execucao=... tentativa=... estrategia=...]`. O nível padrão é
`INFO`: início da tarefa, sessão/dataset, quantidade de candles, início dos
indicadores instanciados pelo grafo, progresso do cálculo, término do cálculo,
início da gravação e conclusão após publicação dos resultados. Interrupções
incluem código/mensagem; falhas inesperadas incluem traceback.

Indicadores e avaliação da estratégia acontecem juntos no processamento dos
candles. A leitura pode ocorrer durante o cálculo; no perfil uniforme os dados
são carregados antes do laço de avaliação. A abertura do candle nos logs é o
horário histórico dos dados em milissegundos Unix; o timestamp no início da
mensagem é o momento em que o worker executa a operação.

O progresso é verificado a cada 100 candles e exibido no máximo uma vez a cada
`CANDLELAB_LOG_PROGRESS_SECONDS` (5 segundos por padrão). Tarefas pequenas podem
terminar antes do primeiro aviso periódico e sempre registram a quantidade final
processada. Isso evita escrever uma mensagem por candle em `INFO`.

Para ver parâmetros e sinais de compra/venda com motivo e abertura do candle:

```bash
CANDLELAB_LOG_LEVEL=DEBUG uv run python -m candlelab.worker
```

Também é possível configurar no `.env`:

```dotenv
CANDLELAB_LOG_LEVEL=INFO
CANDLELAB_LOG_PROGRESS_SECONDS=5
```

Níveis aceitos: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. Parâmetros textuais
com mais de 200 caracteres são resumidos pelo tamanho, evitando despejar snapshots
inteiros no terminal. `DEBUG` pode gerar muitas mensagens de sinais; use-o para
investigações. Essas configurações são aplicadas pelo worker; o servidor HTTP
mantém a configuração de logs do Uvicorn.

Com Docker, recrie o worker após alterar as variáveis do `.env` e acompanhe:

```bash
docker compose up -d --build worker
docker compose logs -f worker
```

### Métricas, fila e cancelamento

`GET /api/v1/runs/{run_id}` e as listagens de execuções agora incluem
`created_at`, `started_at`, `first_started_at`, `completed_at`, `cancelled_at`,
`worker_id`, `attempts`, `processed_candles` e `metrics`. Registros antigos
continuam legíveis; métricas ausentes são retornadas como `null`.

As métricas da última tentativa incluem:

| Campo | Significado |
| --- | --- |
| `prepare_seconds` | Preparação e consultas de metadados |
| `read_seconds` | Tempo gasto avançando os iteradores de candles, incluindo intrabarras |
| `compute_seconds` | Tempo do motor descontando a leitura dos candles; inclui controles de execução |
| `write_seconds` | Gravação, renovação da posse e publicação dos resultados |
| `cache_seconds` | Chave, consulta, validação e serialização do cache de análise |
| `total_seconds` | Tempo total observado no worker, sem o tempo em fila |
| `cpu_seconds` | CPU consumida pelo processo durante a tentativa |
| `queue_wait_seconds` | Intervalo da criação até a primeira posse da tarefa |
| `worker_peak_rss_mb` | Pico acumulado de memória residente do processo em MiB |
| `candles_read`, `intrabars_read` | Quantidades efetivamente lidas |
| `analysis_cache_hit` | Se os cálculos da análise foram reutilizados |

O pico de memória pertence ao processo inteiro e pode refletir tarefas anteriores;
não representa a memória exclusiva da tarefa. O progresso é persistido no máximo
uma vez por intervalo de log, verificado a cada 100 candles. As métricas finais
são atualizadas logo após o processamento; por um breve intervalo após a publicação
elas ainda podem estar ausentes. Uma tentativa antiga não sobrescreve métricas de
uma tentativa nova.

Para consultar a fila persistida no MongoDB:

```bash
curl -s http://localhost:8000/api/v1/worker-queue
```

A resposta informa contagens por estado, leases expirados, workers que possuem
uma tarefa com lease válido, idade da tarefa mais antiga em espera e médias das
métricas de execuções concluídas que possuem esses dados. `active_workers` não
inclui processos ociosos. Esses números não dependem da quantidade de avisos no
Redis. A tomada de tarefas prioriza a data de criação, com desempate pelo ID.

Para cancelar uma tarefa em espera ou em execução:

```bash
curl -s -X POST http://localhost:8000/api/v1/runs/ID_DA_EXECUCAO/cancel
```

O estado passa atomicamente para `cancelled`, impedindo posse e publicação de
resultados. O worker interrompe o cálculo cooperativamente nos pontos de controle,
verificados durante a leitura e a cada 100 candles. As consultas de controle são
limitadas por `CANDLELAB_CANCEL_CHECK_SECONDS` (1 segundo por padrão); um cálculo
lento dentro de um candle pode levar mais tempo para perceber o cancelamento.
A gravação também valida a posse por lote. Séries parciais são removidas ao perceber
o cancelamento; a exclusão posterior da tarefa remove qualquer resíduo inacessível.

Repetir o cancelamento de uma tarefa cancelada é seguro. Uma tarefa já concluída
ou com falha retorna `409`; ID inexistente retorna `404`. Tarefas canceladas podem
ser excluídas por `DELETE /api/v1/runs/{run_id}`. Clientes devem aceitar o novo
estado terminal `cancelled`; o contrato atualizado está em `docs/openapi.json`.

### Reutilização de análises de indicadores

O worker pode reutilizar uma análise completa de indicadores de outra execução.
A chave inclui hash do conteúdo do dataset, ativo, intervalo, parâmetros,
políticas, código de domínio, versões do Python e bibliotecas de cálculo e o lock
de dependências quando disponível. Os valores decimais permanecem strings, com
validação do conteúdo e da quantidade de candles ao recuperar o cache.

O cache usa o Redis de cache, TTL `CANDLELAB_CACHE_TTL` (300 segundos por padrão)
e tamanho máximo `CANDLELAB_ANALYSIS_CACHE_MAX_BYTES` (8 MiB por entrada).
`CANDLELAB_ANALYSIS_CACHE_ENABLED=false` desativa essa reutilização. Resultados
acima do limite são calculados e persistidos normalmente. Falha, descarte ou
conteúdo inválido no Redis provoca cálculo normal, com recuo curto nas tentativas
de cache após uma falha de conexão.

Esse reaproveitamento cobre análises completas idênticas. Backtests preservam o
estado próprio de estratégia e carteira; dentro de cada execução, o grafo já
compartilha indicadores de mesmo ID e parâmetros entre componentes compatíveis.
Novas execuções continuam validando existência do dataset, cancelamento e posse,
e publicam seus próprios resultados no MongoDB, inclusive quando usam cache.

### Comparar e ajustar a quantidade de workers

Use um dataset representativo para comparar 1, 2 e 4 processos:

```bash
uv run python -m candlelab.benchmark_workers \
  --input tests/fixtures/candles-btcusdt-spot-5m_2026-08-19T0000Z_a_2026-08-22T0000Z.json \
  --workers 1 2 4 --jobs 8 --repeats 3 \
  --output /tmp/candlelab-worker-benchmark.json
```

O comando usa o MongoDB configurado, cria bancos exclusivos
`candlelab_benchmark_*` e os remove ao terminar. Não usa a fila Redis nem altera
tarefas da aplicação. Ele mede o processamento de um lote de backtests com workers
já inicializados, incluindo leitura e gravação no MongoDB. Upload, inicialização
dos processos e latência de notificação ficam fora do tempo comparado. As rodadas
alternam a ordem das configurações. Os workers de benchmark usam logs em `WARNING`.

O relatório contém taxa de tarefas, CPU, soma dos picos individuais de memória e
tempos por etapa. A recomendação escolhe a menor quantidade de workers que fica
a até 5% da maior mediana de tarefas/s. A soma dos picos individuais não é uma
medida de consumo simultâneo exato. Use `--strategy-id` e `--parameters` (objeto
JSON) para representar outras estratégias, `--symbol`/`--interval` para outros
datasets e `--timeout-seconds` para limitar cada rodada (600 segundos por padrão,
após a inicialização). O processo precisa poder criar e remover seus bancos de
teste. Uma interrupção forçada do processo principal pode deixar um banco temporário.

Medição local de 28/11/2026, `SMA_CROSS@1`, 865 candles, 8 tarefas por rodada,
3 repetições por configuração:

| Workers | Mediana de tarefas/s | Mediana da soma dos picos de memória |
| --- | --- | --- |
| 1 | 4,70 | 55,0 MiB |
| 2 | 9,94 | 109,9 MiB |
| 4 | 16,18 | 219,8 MiB |

Relatório completo: [benchmark local](docs/worker_benchmark_2026-11-28.json).
O ganho de aproximadamente 3,44 vezes com 4 workers se aplica a esse lote pequeno;
repita a medição com a carga real antes de escolher a configuração de uso contínuo.

No Compose, configure `WORKER_REPLICAS` no `.env` (padrão 1) ou use `--scale`:

```bash
docker compose up -d --build --scale worker=4 api worker redis redis-queue
```

No desenvolvimento com `uv`, cada terminal adicional executando
`uv run python -m candlelab.worker` inicia mais um processo independente. Reinicie
API e workers para aplicar o novo contrato e as configurações. O Redis de
notificações deve estar disponível para despertar os workers imediatamente;
sem ele, continua valendo a recuperação pelo polling do MongoDB.

## Usar por HTTP

```bash
curl -s http://localhost:8000/api/v1/instruments
curl -s http://localhost:8000/api/v1/strategies
curl -s -X POST http://localhost:8000/api/v1/datasets \
  -F symbol=BTCUSDT -F interval=5m \
  -F file=@tests/fixtures/btcusdt-5m.json
```

O upload exige JSON Binance de 12 posições, símbolo e intervalo. O símbolo é
normalizado para maiúsculas e `display_symbol` informa `BTC/USDT` ou `ETH/USDT`.
O parser valida tipos estritos, OHLC, volumes, timestamps, alinhamento, duração,
duplicatas, ordem e continuidade. Diagnósticos usam índices de linha base zero.
Limites padrão: arquivo de 32 MiB, 300.000 candles. A camada HTTP também limita o
corpo completo a esse tamanho mais 64 KiB de envelope multipart.

Consulta sob demanda à Binance, JSON mínimo:

```json
{"symbol":"BTCUSDT","interval":"5m"}
```

```bash
curl -s -X POST http://localhost:8000/api/v1/datasets/binance \
  -H 'Content-Type: application/json' \
  -d '{"symbol":"BTCUSDT","interval":"5m"}'
```

Consulta com período e limite por página:

```json
{"symbol":"BTCUSDT","interval":"5m","startTime":"2026-08-19T00:00:00Z","endTime":"2026-08-22T00:00:00Z","limit":1000}
```

```bash
curl -s -X POST http://localhost:8000/api/v1/datasets/binance \
  -H 'Content-Type: application/json' \
  -d '{"symbol":"BTCUSDT","interval":"5m","startTime":"2026-08-19T00:00:00Z","endTime":"2026-08-22T00:00:00Z","limit":1000}'
```

A chamada externa inicial correspondente é:

```bash
curl --request GET --url 'https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=5m&startTime=1787097600000&endTime=1787356800000&limit=1000'
```

O backend mantém esse endpoint público fixo e converte somente datas presentes,
exigindo `YYYY-MM-DDTHH:mm:ssZ`, calendário válido e época Unix ou posterior.
Sem `limit`, ele permanece ausente e a Binance usa seu padrão de até 500 candles.
Sem as duas datas, há uma página: recentes, a partir do início, ou até o fim,
conforme os filtros enviados. Com ambas, pagina até exceder `endTime` inclusivo ou
receber página vazia. O próximo início é a última abertura mais a duração.
Somente candles já fechados no instante inicial da aquisição entram no snapshot.
Timeout e retentativas são limitados; `Retry-After` é respeitado. Se a espera exigida
exceder o orçamento configurado, retorna 503 para nova consulta posterior.
Falhas de página ou sequência não publicam datasets parciais.

O campo `name` do dataset guarda o nome original do arquivo JSON (incluindo a extensão).
Na aquisição pela Binance, é gerado como `simbolo_intervalo_inicio_fim`, por exemplo
`btcusdt_1m_2026-11-13T1300Z_2026-11-13T1800Z`, com datas em UTC. Quando uma data
não é informada, usa-se a primeira ou última abertura retornada. Ao reutilizar um
snapshot com o mesmo conteúdo, o nome é atualizado para o da aquisição mais recente;
a identidade e os candles permanecem os mesmos. Conjuntos antigos sem `name` recebem
um nome gerado a partir do par, intervalo e período nas respostas da API.

Copie o `id` do dataset retornado e crie uma sessão:

```bash
curl -s -X POST http://localhost:8000/api/v1/sessions \
  -H 'Content-Type: application/json' \
  -d '{"name":"BTC 5m","dataset_id":"DATASET_ID","initial_cash":"1000","fee_rate":"0.001"}'
curl -s -X POST http://localhost:8000/api/v1/sessions/SESSION_ID/runs \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: exemplo-sma-1' \
  -d '{"strategy_id":"SMA_CROSS@1","parameters":{"short_window":9,"long_window":21}}'
curl -s http://localhost:8000/api/v1/runs/RUN_ID
curl -s 'http://localhost:8000/api/v1/runs/RUN_ID/series?kind=indicators&limit=100'
curl -s 'http://localhost:8000/api/v1/runs/RUN_ID/series?kind=events&limit=100'
curl -s 'http://localhost:8000/api/v1/runs/RUN_ID/series?kind=equity&limit=100'
```

O `POST` de execução retorna 202; faça polling de `queued`, `running`, `completed`
ou `failed`. Séries ficam disponíveis após `completed`. Sessões são imutáveis:
novos valores de caixa/taxa exigem nova sessão. Cada run começa novamente com o
caixa inicial e posição zero. A mesma chave por sessão reutiliza a run quando a
estratégia e os parâmetros efetivos são iguais; outra requisição recebe 409.

Listagens de datasets, sessões e runs usam `{items,next_cursor}`. Aceitam `limit`
de 1 a 1000 e `cursor` opaco retornado na página anterior. Em candles e séries,
`from_ms` é inclusivo e `to_ms` exclusivo. O cursor pertence à mesma consulta e
filtros; o tamanho da página pode mudar. O limite de listagem é independente do
limite de consulta Binance. A lista de runs usa `/sessions/{id}/runs`.

Erros têm `{error:{code,message,details}}`: 422 para validação, 404 para recurso
ausente, 409 para idempotência/séries indisponíveis, 502 para resposta externa
inválida e 503 para indisponibilidade de dependência. Um run com falha guarda esse
mesmo envelope em `error`. Valores financeiros/indicadores/percentuais são strings
decimais canônicas; timestamps `_ms` são inteiros UTC. `"2.5"` em `_pct` significa
2,5 pontos percentuais. Taxa `"0.001"` é 0,1%.

### Análises independentes de indicadores — 0.4.0

Consulte os 137 cálculos disponíveis, seus parâmetros e saídas:

```bash
curl -s http://localhost:8000/api/v1/indicators
curl -s -X POST http://localhost:8000/api/v1/sessions/SESSION_ID/analyses \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: exemplo-analise-1' \
  -d '{"indicators":[{"key":"media","indicator_id":"SMA@1","parameters":{"period":10}},{"key":"forca","indicator_id":"RSI@1","parameters":{"period":14},"outputs":["value"]}]}'
```

Substitua `SESSION_ID` pelo ID da sessão criada anteriormente. A resposta é HTTP
202, com `kind: analysis` e `summary: null`. São aceitas de 1 a 8 seleções com
chaves únicas; `outputs` é opcional e restringe as saídas publicadas. A análise
produz indicadores e metadados, sem operações ou métricas financeiras.

Use o `id` retornado como `RUN_ID` para acompanhar e consultar os valores após
`completed`:

```bash
curl -s http://localhost:8000/api/v1/runs/RUN_ID
curl -s 'http://localhost:8000/api/v1/runs/RUN_ID/series?kind=indicators&limit=100'
```

As saídas recebem prefixos como `media__value`; valores em aquecimento são `null`.
O campo opcional `dataset_sources` vincula datasets já importados a seleções de
correlação ou amplitude, usando a forma
`{"chave_da_selecao":{"ETHUSDT":"DATASET_ID"}}`. Os vínculos devem corresponder
aos símbolos, intervalos e cobertura exigidos pelo cálculo; os snapshots são
validados e congelados antes da fila. Consulte o [contrato de correlação](docs/correlacao_retornos_v0.4.0.md)
e a [entrega atual](docs/entrega_consolidada_v0.4.0.md).

### Perfil comum de execução e intrabarras — 0.4.0

Para executar uma estratégia OHLCV com o contrato financeiro comum, envie
`execution` no pedido de backtest:

```bash
curl -s -X POST http://localhost:8000/api/v1/sessions/SESSION_ID/runs \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: exemplo-perfil-1' \
  -d '{"strategy_id":"SMA_CROSS@1","parameters":{"short_window":9,"long_window":21},"execution":{"contract":"UNIFORM_SPOT@1","stop_loss_pct":"3","take_profit_pct":"6"}}'
```

Os padrões são slippage de 5 bps, nocional mínimo de 5 USDT, alocação de 95%,
stop/alvo desativados e `end_policy: liquidate`. A comissão vem da sessão.
O perfil substitui custos e proteções da estratégia, preservando seus sinais.
Sem `execution`, o endpoint `/runs` mantém a política nativa da estratégia.
Estratégias que exigem dados auxiliares usam seus motores próprios e não aceitam
o perfil comum.

Para intrabarras, acrescente `intrabar_dataset_id: "DATASET_1M_ID"` dentro de
`execution`. Importe antes um dataset de 1m do mesmo símbolo, cobrindo exatamente
o principal de 5m ou 1h e reconstruindo seus OHLC, sem minutos extras ou lacunas.
Os sinais observam o fechamento principal; a execução usa os minutos seguintes,
com prioridade conservadora de stop em ambiguidades dentro do minuto.

### Execuções trimestrais independentes — 0.4.0

```bash
curl -s -X POST http://localhost:8000/api/v1/sessions/SESSION_ID/quarterly-runs \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: exemplo-trimestres-1' \
  -d '{"strategy_id":"SMA_CROSS@1","parameters":{"short_window":9,"long_window":21}}'
```

Esse endpoint exige `Idempotency-Key` e aceita o mesmo corpo de `/runs`, inclusive
`combination_id` para configurações salvas compatíveis e `execution` opcional.
Retorna HTTP 202 com `contract: INDEPENDENT_UTC_QUARTERS@1`,
`initial_cash_per_session` e `items`; cada item contém `quarter`, `partial`,
`session_id` e `run`. Consulte cada `run.id` nos endpoints de acompanhamento e séries.

São criados datasets recortados e sessões independentes por trimestre UTC, com
capital reiniciado e liquidação final. São aceitos de 1 a 100 trimestres; `partial`
identifica recortes que não cobrem o trimestre completo. Nas estratégias OHLCV,
omitir `execution` aplica o perfil comum com seus padrões e liquidação final.
Estratégias com dados auxiliares mantêm o motor nativo e também liquidam ao final;
as fontes são validadas no dataset pai e recortadas por trimestre, inclusive nas
combinações salvas/aninhadas. Veja o [fechamento atual](docs/fechamento_pendencias_v0.4.0.md).

## Motor e estratégias

O domínio não importa HTTP, MongoDB ou Redis. `simulate` recebe candles, estratégia,
parâmetros, caixa, taxa e passo. O registro em `candlelab/domain/strategies.py`
publica **56 estratégias/componentes canônicos e oito aliases na 0.4.0**. O catálogo independente de
cálculos publica **137 itens** em `GET /api/v1/indicators`. O executor interno de
composição não é uma opção pública adicional. As quatro opções originais são:

| ID | Padrões | Regra |
| --- | --- | --- |
| `SMA_CROSS@1` | 9/21 | Cruzamentos estritos com igualdade anterior permitida |
| `EMA_CROSS@1` | 9/21 | Mesmo cruzamento; semente SMA, alpha 2/(N+1) |
| `RSI_REVERSION@1` | 14, 30/70 | Saída da sobrevenda/sobrecompra; Wilder com semente SMA |
| `SMA_RSI_FILTER@1` | 9/21, RSI 14, confirmação 50 | BUY por cruzamento e RSI >= confirmação; SELL por SMA |

Entre os itens preservados da versão 0.2.0 estão 12 estratégias individuais e seis combinações, conforme o
[guia de estratégias do CandleLab Web](../candlelab-web/docs/estrategias_v0.2.0.md).
Os parâmetros e descrições ficam em `candlelab/domain/tutorial_catalog.py`; as versões corrigidas são registradas em `candlelab/domain/rule_updates.py`. O endpoint
`GET /api/v1/strategies` publica os parâmetros, limites e padrões efetivos.

### Estratégias individuais da versão 0.2.0 preservadas

| ID | Padrões (exceto dados auxiliares) | Regra |
| --- | --- | --- |
| `TREND_FOLLOWING@1` | `{"stop_pct": "3", "short_window": 8, "long_window": 21}` | EMA curta cruza acima da longa e preço acima de ambas; saída ao perder EMA longa. |
| `MOMENTUM@1` | `{"stop_pct": "3", "roc_period": 5, "ema_period": 10, "volume_period": 20}` | ROC positivo crescente, EMA ascendente e volume acima da média anterior; saída na desaceleração. |
| `MEAN_REVERSION@1` | `{"stop_pct": "3", "period": 20, "deviations": "2", "adx_period": 14, "adx_limit": "25"}` | Retorno à banda inferior com ADX baixo; saída na média. |
| `GRID_TRADING@1` | `{"stop_pct": "3", "lookback": 20, "levels": 5}` | Grade congelada na primeira janela; uma ordem por candle e um lote de inventário por ciclo. |
| `BREAKOUT@1` | `{"stop_pct": "3", "lookback": 20, "atr_period": 14, "atr_multiple": "2", "min_atr_pct": "0.1"}` | Fechamento acima da máxima anterior com filtro ATR; saída no nível rompido ou trailing ATR. |
| `SWING_TRADING@1` | `{"stop_pct": "3", "lookback": 20, "min_reward_risk": "2"}` | Reação a suporte anterior com SMA20 e retorno/risco mínimo; saída na resistência. |
| `SCALPING@1` | `{"stop_pct": "3", "max_spread_bps": "10", "target_pct": "0.5", "max_hold": 3}` | Recuperação da VWAP diária UTC com spread estreito e fluxo positivo; alvo/stop/tempo. |
| `ARBITRAGE@1` | `{"min_edge_bps": "1", "transfer_rate": "0"}` | Compra no ask de A e venda simultânea no bid de B, ou direção inversa, se margem líquida positiva. |
| `DCA@1` | `{"every_candles": 24, "start_index": 1}` | Três compras de orçamento igual (caixa inicial/3 incluindo taxa); não força venda. |
| `MARKET_MAKING@1` | `{"stop_pct": "3"}` | Cotação passiva no bid/ask observado; próxima observação confirma fill explícito da ordem anterior. |
| `PAIRS_TRADING@1` | `{"stop_pct": "3", "period": 20, "entry_z": "2", "stop_z": "4", "borrow_rate_per_candle": "0.00001"}` | Z-score causal BTC/ETH: compra BTC e vende ETH a descoberto com nocionais iguais; encerra as duas pernas na normalização/stop. |
| `MACHINE_LEARNING@1` | `{"stop_pct": "3", "buy_probability": "0.6", "sell_probability": "0.5"}` | Compra acima do limiar externo; vende abaixo do limiar de saída ou stop. |

### Receitas da versão 0.2.0 preservadas

| ID | Padrões (exceto dados auxiliares) | Regra |
| --- | --- | --- |
| `EMA_ADX_ATR@1` | `{"stop_pct": "3", "short_window": 8, "long_window": 21, "atr_period": 14, "atr_multiple": "2", "adx_limit": "25"}` | EMA curta acima da longa, ADX forte e confirmação de alta; saída por trailing ATR. |
| `RSI_BOLLINGER@1` | `{"stop_pct": "3", "period": 20, "deviations": "2", "rsi_period": 14, "recovery": "30"}` | RSI cruza recuperação e preço retorna à banda inferior no mesmo candle; saída na média. |
| `BREAKOUT_VOLUME_ATR@1` | `{"stop_pct": "3", "lookback": 20, "atr_period": 14, "atr_multiple": "2", "min_atr_pct": "0.1", "volume_period": 20, "volume_multiple": "1"}` | Rompimento da máxima anterior com volume maior que média anterior; saída no nível/trailing ATR. |
| `MACD_EMA_RSI@1` | `{"stop_pct": "3", "ema_period": 21, "rsi_period": 14, "rsi_min": "40", "rsi_max": "70"}` | MACD12/26 cruza sinal9, preço acima EMA21 e RSI na faixa; saída na perda de força MACD. |
| `GRID_ADX_ATR@1` | `{"stop_pct": "3", "lookback": 20, "levels": 5, "atr_period": 14, "adx_limit": "20", "atr_multiple": "1"}` | Grade em regime ADX baixo, espaçamento ATR congelado; desliga em rompimento ou ADX forte. |
| `MOMENTUM_RANKING@1` | `{"stop_pct": "3", "roc_period": 5, "ema_period": 10, "volume_period": 20, "top_n": 3, "min_liquidity": "1000000", "min_roc": "0"}` | Momentum confirmado e BTC elegível no ranking de ROC de universo líquido; sai quando perde seleção. |

Scalping, Arbitragem, Market Making, Pairs Trading, Machine Learning e Momentum +
Ranking exigem dados auxiliares em `parameters.auxiliary_json`, como string contendo
um array JSON com uma observação por abertura do dataset. Pairs Trading e Momentum +
Ranking exigem dataset BTCUSDT. Machine Learning consome probabilidades externas;
não treina modelos. Consulte os formatos e as hipóteses de execução no
[guia de estratégias e importação](docs/estrategias_v0.2.0.md).

Nas estratégias adicionais, stops percentuais e trailing ATR são avaliados no
fechamento para execução na abertura seguinte. DCA divide o orçamento em três
compras; Grid usa ordens limitadas; Arbitragem simula duas pernas atômicas; Market
Making depende de flags externas de execução; Pairs Trading inclui colateral e
empréstimo de ETH. Essas regras usam `CANDLELAB_ENGINE@2` e
`TUTORIAL_NEXT_OPEN_LIMITS_COLLATERAL@1`. As quatro estratégias originais preservam
`CANDLELAB_ENGINE@1` e `NEXT_OPEN_ALL_IN_KEEP_OPEN@1`.

Janelas/períodos são inteiros de 1 a 10.000, curta < longa. O RSI precisa de N+1
fechamentos; cruzamentos exigem duas observações prontas. Aquecimento usa `null`;
execuções sem prontidão têm diagnóstico `INSUFFICIENT_WARMUP`. RSI plano vale 50,
só altas 100 e só baixas 0. Os parâmetros efetivos publicados na run permitem ao
frontend desenhar os limiares do RSI.

Para cadastrar uma estratégia, defina um modelo de parâmetros, implemente
`on_close(candle) -> Evaluation(values, ready, side, reason)` e registre um novo
`StrategySpec` com ID versionado e fábrica de instância nova. Indicadores existentes
são reutilizáveis. A estratégia só observa fechamentos; não recebe carteira.
Declare gatilho, filtros e saída; teste aquecimento e causalidade. Preserve versões
anteriores e seus padrões. O catálogo HTTP deriva do registro e do JSON Schema dos
parâmetros. Novas estratégias não exigem alterações no motor financeiro.

Nas quatro estratégias originais, o sinal fica disponível no fechamento e
preenche na abertura seguinte, sem slippage. O evento sinal ancora o candle avaliado; o fill registra outra âncora,
preço e timestamp, vinculado por `signal_id`. Último sinal: `NO_FUTURE_OPEN`.
BUY com posição aberta, SELL sem posição e quantidade nula ficam diagnosticados.
BUY calcula o piso exato de `caixa/(open*(1+taxa))` no passo e debita bruto+taxa.
SELL liquida a posição e credita bruto−taxa. Só fills geram movimentos no ledger.
A posição final permanece aberta e é marcada pelo último fechamento.

A curva tem um ponto por fechamento; seu pico inicial é o caixa inicial. Drawdown
máximo é calculado nessa curva. Realizado é venda líquida menos custo de entrada
com taxa; não realizado é marcação menos custo aberto, sem taxa hipotética de
saída. Sempre é verificado `patrimônio_final − caixa_inicial = realizado + não_realizado`.
A taxa de acerto é `null` sem operações encerradas. Contagens são inteiros.

Política `DECIMAL50_HALF_EVEN_MONEY120_V1`: entradas sem expoente, até 24 dígitos,
12 casas, módulo até 10^12. Recorrências de indicadores usam Decimal com precisão
50 e HALF_EVEN, isolado do contexto externo. Essa precisão integra a decisão;
a serialização não arredonda novamente. Contabilidade usa precisão 120 e rejeita
aritmética inexata. Patrimônio/caixa são limitados a 10^48 USDT e posição a 10^60
unidades; excesso falha explicitamente. Razões percentuais usam precisão 120 com
HALF_EVEN. Piso da quantidade e comparação de drawdown usam razões exatas, sem
float. A run preserva versões do motor, execução, passo e política numérica.

## Persistência e recuperação

- `datasets` mantém a identidade única origem/par/intervalo/hash canônico e estados
  `importing`/`published`; `candles` guarda documentos individuais, com índice único
  `(dataset_id,open_time_ms)` e lotes configuráveis.
- O conteúdo inteiro é validado antes da escrita. IDs de linhas determinísticos e
  imutáveis permitem completar lotes interrompidos repetindo a mesma importação.
  Somente após a contagem integral o snapshot é publicado; concorrentes convergem
  para o mesmo dataset. Importações abandonadas ficam ocultas e podem ser retomadas.
- `acquisitions` guarda todas as procedências, separadas para evitar um documento
  crescente: upload com nome/hash do arquivo ou API com parâmetros efetivos e corte
  temporal. Upload e API que normalizam para o mesmo snapshot reutilizam a identidade.
- `sessions` e `runs` guardam configurações e snapshots; `series` guarda documentos
  individuais por run/tentativa/tipo. Inclui indicadores, eventos, patrimônio, ledger
  e avaliações com prontidão, motivo e vínculo ao sinal.
- O worker toma tarefas atomicamente, renova lease a cada 1/3 do prazo e identifica
  cada tentativa. Resultados são isolados por tentativa. Conclusão/falha exigem posse
  vigente; worker antigo não publica sobre o novo. Tarefa `running` com lease expirado
  é retomada. Séries de tentativas incompletas permanecem ocultas para auditoria.
- Redis guarda páginas de candles e séries de execuções concluídas (indicadores,
  eventos e patrimônio), com TTL de 300 segundos por padrão, configurável por
  `CANDLELAB_CACHE_TTL`. Consultas repetidas reutilizam a página sem reler a coleção
  de séries. As chaves incluem execução, tentativa publicada, tipo, paginação e
  intervalo de tempo. A existência e o estado da execução são verificados no MongoDB
  antes do cache, preservando exclusões e ocultando tentativas incompletas.
  Queda, perda de cache ou JSON inválido provocam leitura pelo MongoDB;
  tarefas e resultados nunca dependem
  do cache. O Compose limita sua memória e permite descarte por LRU.

## Referências e validação

Consultei o ReplayQuant local no commit `92eb2dd0bcef9fe22b430cf57108bfb32b473a57`
(README, motor, SMA, métricas e testes da Sprint 08) e as especificações
[Sprint 08](https://github.com/cams7-ai/replayquant/blob/main/docs/sprint08.md),
[Sprint 10](https://github.com/cams7-ai/replayquant/blob/main/docs/sprint10.md),
[Sprint 11](https://github.com/cams7-ai/replayquant/blob/main/docs/sprint11.md) e
[Sprint 13](https://github.com/cams7-ai/replayquant/blob/main/docs/sprint13.md)
no HEAD remoto `a31b40f395f3fc74015dd3838c6e5abcee183b4d`.
Regras adaptadas: próxima abertura causal, igualdade em cruzamentos, sementes
EMA/RSI, instrumentos por catálogo, posição preservada, ledger e reconciliação,
ausência de taxa de saída hipotética e procedência de snapshots. Nesta API, a compra
usa todo o caixa com piso, não o orçamento de risco do ReplayQuant. Indicadores
usam Decimal50 versionado em vez de recorrências Fraction. SQLite/CSV da referência
são substituídos por MongoDB/JSON Binance. Não copiei código nem assets: o repositório
consultado não declara licença geral. A implementação e as fixtures pequenas são
originais deste projeto.

Também foram consultados os contratos oficiais de
[klines](https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints#klinecandlestick-data)
e da [API Spot](https://developers.binance.com/docs/binance-spot-api-docs/rest-api).
A especificação solicitada está em [docs/prompt_261114.md](docs/prompt_261114.md).
O registro de comandos e resultados fica em [docs/validacao.md](docs/validacao.md).

As fixtures pequenas BTCUSDT e ETHUSDT são sintéticas e verificam comportamento,
sem representar dados da exchange. O anexo local de 865 candles está incluído em
`tests/fixtures/candles-btcusdt-spot-5m_2026-08-19T0000Z_a_2026-08-22T0000Z.json`
e é usado por padrão no teste de aceitação. Origem, limitações de procedência e hash estão em
[fixtures](tests/fixtures/README.md). `CANDLELAB_ACCEPTANCE_FILE` permite selecionar outro arquivo.
O teste confere primeira/última abertura, quantidade e rejeição de `1m`.

Os testes unitários/HTTP simulam Binance e MongoDB; integração real é habilitada
por `CANDLELAB_TEST_MONGO_URI` e `CANDLELAB_TEST_REDIS_URL` (banco temporário isolado):

```bash
CANDLELAB_TEST_MONGO_URI=mongodb://localhost:27017 \
CANDLELAB_TEST_REDIS_URL=redis://localhost:6379/0 uv run pytest -m integration -q
uv run pytest tests/test_acceptance.py -q
# Para testar outro arquivo:
CANDLELAB_ACCEPTANCE_FILE=/caminho/arquivo.json uv run pytest tests/test_acceptance.py -q
```

Para validar as notificações em um Redis real, sem depender de MongoDB real:

```bash
CANDLELAB_TEST_QUEUE_REDIS_URL=redis://localhost:6380/0 uv run pytest tests/test_job_queue.py -m integration -q
```

Não há autenticação: a configuração fornecida publica API, MongoDB e Redis em
todas as interfaces IPv4 para acesso em rede confiável. Upload e simulação sobre snapshots existentes funcionam sem internet;
a instalação inicial de dependências e imagens requer acesso aos registries.

## Histórico — versão 0.2.0

O [prompt desta versão](docs/prompt_261116_v0.2.0.md) foi criado antes das alterações e executado neste projeto. Consulte o [guia de estratégias e importação](docs/estrategias_v0.2.0.md) para as 18 novas opções, regras, padrões e hipóteses de execução. As quatro opções anteriores permanecem disponíveis. A entrada auxiliar é importada por processamento, com snapshot persistido e validação de cobertura temporal; não há dados externos fabricados automaticamente. Suporte adicional a candles de 1 hora.

Veja os [resultados de validação 0.2.0](docs/validacao_v0.2.0.md).


## Histórico — cadastro e execução de combinações na 0.3.0

Esta seção registra a evolução das combinações. As contagens descrevem as etapas
originais; o catálogo atual contém 56 estratégias/componentes canônicos e oito aliases. O suporte a grupos
aninhados e grades descrito nas subseções posteriores amplia a primeira entrega.

[Prompt executado](docs/prompt_261119_v0.3.0.md) · [Validação](docs/validacao_v0.3.0.md).

Os cadastros ficam na coleção MongoDB `strategy_combinations`, com índices únicos para ID e nome normalizado por `casefold`. API e worker precisam ser reiniciados com o código 0.3.0; o frontend requer CORS com GET/POST/PUT/DELETE, já configurado. Os 22 itens anteriores do catálogo continuam disponíveis.

- GET `/api/v1/strategy-combinations`: `{ "items": [...], "next_cursor": null }`.
- POST `/api/v1/strategy-combinations`: cria e retorna cadastro (201).
- PUT `/api/v1/strategy-combinations/{id}`: substitui definição validada e retorna cadastro (200).
- DELETE `/api/v1/strategy-combinations/{id}`: exclui somente cadastro (204). Configurações personalizadas em uso retornam 409 `CONFIGURATION_IN_USE`.

Nome: 1–200 caracteres após remover espaços externos; nomes repetidos ignorando caixa retornam 409. ID inexistente retorna 404; dados inválidos retornam 422 no contrato HTTP atual. Não há alteração retroativa de processamentos.

Exemplo de composição livre:

```json
{
  "name": "SMA e EMA",
  "kind": "custom",
  "members": [
    {"strategy_id": "SMA_CROSS@1", "parameters": {"short_window": 5, "long_window": 21}},
    {"strategy_id": "EMA_CROSS@1", "parameters": {"short_window": 8, "long_window": 21}}
  ],
  "buy_rule": "all",
  "sell_rule": "any"
}
```

São aceitos de 2 a 8 membros distintos cujo `combinable` no catálogo seja `true`. Parâmetros são validados/normalizados pelo mesmo registro das execuções diretas. A lista inclui as quatro estratégias legadas, Trend Following, Momentum, Mean Reversion, Breakout, Swing Trading e as combinações EMA/ADX/ATR, RSI/Bollinger, Breakout/Volume/ATR e MACD/EMA/RSI. DCA, grid e estratégias com dados auxiliares/múltiplas pernas não são elegíveis para composição genérica. Não se aceita referência a outro cadastro nem ao executor customizado dentro dos membros.

Cada componente observa o mesmo fechamento e os fills reais da carteira compartilhada. Somente após todos estarem prontos, `all` exige sinal da direção em todos os componentes naquele candle e `any` exige em pelo menos um. Os votos não ficam armazenados de candles anteriores. Quando BUY e SELL satisfazem suas regras simultaneamente, SELL tem prioridade. Stops dos componentes seguem a regra SELL, inclusive quando ela é `all`; a exceção explícita são stops e desativação da própria grade, descritos abaixo. Ordens são executadas na próxima abertura, sem múltiplas carteiras. Composições com grade preservam suas ordens limitadas e parcelas; veja a política de grade abaixo. Indicadores usam prefixo `member_N__`, preservando os aquecimentos como `null`.

Exemplo de configuração salva de uma combinação publicada:

```json
{"name": "EMA ADX ajustada", "kind": "preset", "strategy_id": "EMA_ADX_ATR@1", "parameters": {"short_window": 5, "long_window": 21}}
```

As seis combinações publicadas podem ser usadas como presets, mantendo as políticas originais. Momentum + Ranking continua exigindo `parameters.auxiliary_json` válido e dataset BTCUSDT; a cobertura temporal é revalidada ao iniciar o processamento. Dados auxiliares salvos são específicos de um dataset e não são preenchidos automaticamente.

Para executar, envie a `POST /api/v1/sessions/{id}/runs`:

```json
{"combination_id": "ID_RETORNADO_PELO_CADASTRO"}
```

Esse campo é exclusivo em relação a `strategy_id`; com cadastro, não são aceitos parâmetros sobrescritos nem `auxiliary_filename`. Execuções diretas continuam aceitando os campos anteriores. O Service resolve o cadastro uma vez e persiste `combination_snapshot` completo, parâmetros efetivos e políticas. Composição livre usa o executor interno `CUSTOM_COMBINATION@1`, com JSON canônico em `parameters.definition_json`, motor `CANDLELAB_COMPOSITION@1` e política `SAME_CLOSE_VOTES_NEXT_OPEN@1`; ele não aparece como opção adicional no catálogo. O worker executa o snapshot, independentemente de edições no cadastro. A exclusão do cadastro fica bloqueada enquanto houver processamentos vinculados; snapshots de cadastros removidos por versões anteriores continuam executáveis. Presets continuam usando o ID original da estratégia.

O snapshot entra no hash de idempotência: a mesma chave e configuração retornam a execução anterior; uma configuração alterada com a mesma chave retorna 409. Após excluir o cadastro, novas solicitações por seu ID retornam 404, inclusive tentativas de criação com chave anterior; a consulta da execução antiga continua disponível. Contabilidade Decimal, taxas e conciliação são preservadas.


### Componentes reutilizáveis e agrupamento de combinações

As seis receitas publicadas usam regras compartilhadas de sinal, filtro e saída em `candlelab/domain/components.py`. Os identificadores, parâmetros, aquecimento, valores e regras anteriores são preservados. A confirmação RSI legada também compartilha sua função com o novo componente individual. O catálogo mantém as 22 estratégias e acrescenta 12 componentes; `composition_role` descreve seu papel e `components` descreve as receitas.

Uma combinação livre pode incorporar outra definição em `members[].combination`. O grupo é um snapshot completo, não uma referência ao cadastro de origem. Regras e agrupamentos são preservados; editar a origem não altera o grupo nem execuções históricas. A origem não pode ser excluída enquanto houver vínculos ou cópias cuja origem não possa ser descartada. Membros antigos com `strategy_id` e `parameters` continuam válidos. Membros de grupo deixam esses dois campos vazios; misturar as duas formas é rejeitado.

Filtros autorizam compras independentemente de `all`/`any` e não geram votos de venda. Componentes de saída só participam das vendas. Ao menos um membro de sinal é obrigatório. Grupos seguem os mesmos requisitos de aquecimento e recebem os fills da carteira compartilhada. Há até 8 membros distintos por grupo, 4 níveis e 64 folhas executáveis no total (uma receita publicada conta como uma folha). Snapshots incorporados não criam ciclos de dependência.

Grid Trading e Grid + ADX + ATR podem ser incorporados a combinações livres, inclusive por snapshots e grupos. A árvore aceita uma única grade. O executor preserva preço limite e parcelas da grade; filtros autorizam compras e outros sinais não podem abrir uma posição sem a grade, mesmo com `buy_rule=any`. Saídas adicionais a mercado não herdam limites de venda. Stops e desativação da própria grade encerram o inventário mesmo com `sell_rule=all` ou outros membros em aquecimento. A receita Grid + ADX + ATR mantém seu espaçamento ATR e a desativação por ADX; Grid Trading com filtros e saídas individuais não promete equivalência automática. DCA, dados externos e carteiras especiais não podem ser incorporados a uma combinação livre. Essas estratégias continuam disponíveis no processamento e, quando aplicável, como configurações publicadas.

A regressão compara 110 digests de execuções completas capturados antes da refatoração, além de 16 comparações financeiras entre receitas e composições explícitas dos componentes. Veja `tests/test_composition_regression.py` e `tests/test_nested_combinations.py`. Reinicie API, worker e frontend juntos após atualizar; não é necessária migração dos cadastros existentes.


### Configurações personalizadas

`POST/PUT /api/v1/strategy-combinations` também aceita `kind: strategy`, com `strategy_id` de uma estratégia individual/clássica e seus parâmetros. O tipo mantém membros vazios e regras `buy_rule: all` / `sell_rule: any`, como nas configurações `preset`. Receitas publicadas continuam usando `preset`; as combinações livres continuam usando `custom`. Valores são normalizados e validados pelo mesmo schema do catálogo, inclusive dados auxiliares.

A criação de processamentos já aceita o ID do cadastro via `combination_id`, com snapshot persistido. Configurações compatíveis também podem ser incorporadas a combinações como snapshots, preservando o papel de sinal, filtro ou saída do componente. Não há migração de cadastros anteriores. Atualize API, worker e frontend juntos. Os testes de CRUD, execução, validação, dados externos, preservação de decimais e histórico estão em `tests/test_strategy_configurations.py`.


### Restrição de exclusão de configurações e combinações cadastradas

A exclusão de qualquer cadastro (`kind: strategy`, `custom` ou `preset`) verifica os processamentos de todas as sessões e as cópias incorporadas em combinações, inclusive grupos aninhados. Um processamento ligado diretamente ao cadastro é identificado pelo ID preservado em `combination_snapshot`, mesmo após editar o nome ou os parâmetros da origem. Todos os estados de processamento impedem a exclusão enquanto o registro existir.

Quando há vínculo, DELETE `/api/v1/strategy-combinations/{id}` responde HTTP 409 com `error.code: CONFIGURATION_IN_USE` para configurações personalizadas e `COMBINATION_IN_USE` para combinações livres ou receitas salvas. A lista `error.details` identifica `runs`, `combinations` e `uncertain_copies`. O cadastro não é removido. Depois de remover os registros que impedem a exclusão, a mesma operação pode retornar 204. Um ID inexistente continua retornando 404.

O contrato atual dos grupos armazena cópias sem ID de origem. Uma cópia de `kind: strategy` com a mesma estratégia base e o mesmo nome identifica o vínculo; com outro nome, não é possível descartar uma origem alterada. Nesse caso a API também retorna 409 e informa a cópia ambígua. Cadastros diferentes identificados diretamente nos snapshots de processamentos não são confundidos apenas por usarem a mesma estratégia base. A regra é aplicada na camada de armazenamento, independentemente do frontend. A mesma verificação protege receitas salvas e composições livres. Grupos `preset` são comparados pelo tipo e ID da receita; grupos `custom`, pelo nome ou conjunto de IDs das estratégias base, percorrendo os membros aninhados. Cópias de mesmo nome são tratadas como vínculos; cópias da mesma base com outro nome são ambíguas e impedem a exclusão, conforme a interface. A comparação não depende dos parâmetros ou da ordem dos membros. Processamentos de outro ID de cadastro não impedem a exclusão apenas por usarem a mesma base. Falhas de consulta impedem a remoção e continuam retornando 503.


### Exclusão de conjuntos de candles

DELETE `/api/v1/datasets/{id}` retorna HTTP 409 com `DATASET_IN_USE` se houver qualquer sessão vinculada ao conjunto. A resposta identifica as sessões em `error.details[].sessions`. A API preserva os candles, as sessões, os processamentos e os resultados; não há exclusão em cascata a partir dos candles. Depois de remover as sessões por suas ações próprias, um conjunto sem vínculos pode ser excluído com resposta 204. IDs inexistentes retornam 404.

A verificação acontece antes e depois de marcar o conjunto para exclusão, em conjunto com a validação da criação de sessões. Uma sessão criada durante a checagem impede a exclusão e o conjunto volta a ficar disponível. Falhas na consulta também não autorizam remover os dados.


### Exclusão de sessões

DELETE `/api/v1/sessions/{id}` retorna HTTP 409 com `SESSION_IN_USE` enquanto houver qualquer processamento vinculado, independentemente de seu estado. Os IDs e estados dos vínculos são informados em `error.details[].runs`. A exclusão não remove processamentos, séries, resultados ou relatórios em cascata. Remova os processamentos por suas próprias ações antes de excluir uma sessão; cadastros sem vínculos retornam 204 e IDs inexistentes retornam 404.

A proteção é aplicada na camada de armazenamento, com nova verificação após bloquear a criação de processamentos. Vínculos criados durante a validação ou falhas na consulta mantêm a sessão e seus dados disponíveis.


Verificação da atualização de exclusão (21/11/2026): os testes HTTP/armazenamento abrangem os três tipos de cadastro e todos os estados de processamento, grupos aninhados, cópias ambíguas, snapshots históricos, consultas sem limite de página e falhas do banco. O formato de erro e os endpoints existentes foram preservados; aquela entrega não exigiu migração de dados e manteve a versão 0.3.0. A versão atual do projeto é 0.5.0.


### Paridade entre receitas e componentes

`GRID_TRADING@1` expõe `spacing_mode` (`range` ou `atr`), `atr_period` e `atr_multiple` (Espaçamento ATR). `GRID_REGIME@1` expõe `regime_action` (`filter` ou `disable_grid`). Os padrões `range` e `filter` mantêm as definições anteriores. Para reproduzir `GRID_ADX_ATR@1`, use os dois componentes com as opções `atr` e `disable_grid`, os mesmos parâmetros numéricos e regras all/any. O regime é avaliado antes da grade; a inicialização aguarda seu aquecimento, e o ADX alto desativa a grade permanentemente e encerra a posição a mercado. A árvore aceita uma única grade e a ação de desativação exige uma grade no mesmo grupo, inclusive em grupos internos.

O catálogo publica opções específicas da receita em `components[].parameter_overrides`, além dos parâmetros numéricos da própria receita. Os campos enum publicam nomes de exibição em `x-enum-labels`. A interface permite escolher, validar e persistir essas opções na criação, edição e nos ajustes por execução.

`tests/test_recipe_parity.py` verifica a cobertura de parâmetros de todas as seis receitas e da SMA com RSI, além da equivalência financeira das cinco receitas OHLCV e da SMA com RSI em cenários determinísticos e trajetórias reproduzíveis com parâmetros modificados. Momentum + Ranking continua exigindo dados externos `universe` e não participa da composição livre OHLCV. A receita também encerra posições ao perder elegibilidade, enquanto o componente individual de ranking atua como filtro de compra; não se declara equivalência com uma composição livre. Os 110 digests históricos das receitas e estratégias publicadas continuam preservados.

## Histórico — versão 0.4.0 e estrutura reutilizável

Refatoração e migração dos recursos atuais para separar cálculo, regras, execução e apresentação. Consulte a [arquitetura 0.4.0](docs/arquitetura_v0.4.0.md) e a [validação](docs/validacao_v0.4.0.md). Esta entrega prepara a expansão; não implementa integralmente as 23 estratégias e os 127 indicadores dos relatórios.

## Histórico — correções versionadas e integração na 0.4.0

Na entrega 0.4.0, o catálogo passou a incluir 39 itens: os 34 anteriores e cinco versões corrigidas `@2`, preservando `@1` para histórico. Ranking exige BTC no universo líquido; a recuperação Bollinger exige fechamento dentro das bandas. Configurações existentes não são migradas automaticamente.

Consulte [correções e testes com MongoDB/Redis reais](docs/correcoes_regras_v0.4.0.md).


Estado histórico da entrega: [0.4.0 — validações e pendências](docs/estado_v0.4.0.md).

## Recursos incorporados na versão 0.4.0

### Sazonalidade mensal UTC — 0.4.0

A análise independente agora oferece `SEASONALITY_MONTH@1`: retornos de meses completos, média, desvio amostral e contagem por mês escolhido. Veja [fórmulas, disponibilidade, limites e validação](docs/sazonalidade_v0.4.0.md).

### Perfil do dia UTC anterior — 0.4.0

A análise independente oferece `PRIOR_DAY_VOLUME_PROFILE@1`, aproximação de POC/área de valor por HLC3 de candles reais de 1m. Veja [fórmulas, requisitos, limites e validação](docs/perfil_diario_v0.4.0.md).

### Tabela sazonal dos 12 meses — 0.4.0

A análise independente oferece `SEASONALITY_CALENDAR@1`: tabela dos 12 meses com média, desvio amostral e contagem em uma seleção. Veja [contrato, compatibilidade, qualidade do histórico e validação](docs/calendario_sazonal_v0.4.0.md).

### Razão de candles de alta/baixa — 0.4.0

A análise independente oferece `ADVANCE_DECLINE_BARS@1`: razão e contagens em janela de candles, com dojis sem voto. Veja [fórmula, aquecimento, limites e validação](docs/razao_candles_v0.4.0.md).

### Zigzag na confirmação dos pivôs — 0.4.0

A análise independente oferece `ZIGZAG_CONFIRMED@1`: estado e eventos aceitos por desvio percentual, publicados na confirmação. Consulte [fórmula, disponibilidade e diferença do desenho retrospectivo](docs/zigzag_v0.4.0.md).

### Média dos fechamentos visíveis — 0.4.0

A web oferece a visualização retrospectiva da ficha 117 no controle **Média visível** do gráfico. O viewport não altera os cálculos, snapshots ou exportações do processamento. Veja [uso, precisão, arquitetura e validação](docs/media_visivel_v0.4.0.md).

### Barras de Bollinger — 0.4.0

A web oferece o modo **Barras de Bollinger**, com corpo e pavios da mesma largura nos mesmos OHLC. Consulte [uso, renderização, compatibilidade e validação](docs/barras_bollinger_v0.4.0.md).

### Caixas diárias UTC — 0.4.0

O gráfico oferece caixas retrospectivas H–L por dia UTC, com identificação de cobertura parcial e resumo OHLC. Consulte [uso, limites e validação](docs/caixas_diarias_v0.4.0.md).

### Correlação de retornos entre ativos — 0.4.0

`RETURN_CORRELATION@1` calcula Pearson sobre retornos sincronizados, com snapshot explícito de comparação importável na análise independente. Consulte [formato, disponibilidade, limites e validação](docs/correlacao_retornos_v0.4.0.md).

### Reuso dos cálculos de médias e pivôs — 08/12/2026

`average_calculations.py` concentra as fontes de preço, o acumulador de médias e bandas e a composição de quatro médias do Ribbon. `pivot_calculations.py` concentra as fórmulas de pivôs, incluindo a base tradicional compartilhada. Os componentes em `session_components.py`, `context_components.py` e `calendar_variants.py` usam esses núcleos e mantêm as regras de cada contrato: parâmetros, relógios, âncoras, reinícios e saídas.

O TWAP diário antigo mantém soma por candle, enquanto o configurável mantém peso pela duração. Ribbon `@1` mantém a soma da janela e `@2` mantém os kernels versionados do grafo. Essas diferenças de acumulação ficam explícitas para preservar arredondamentos e compatibilidade. O VWAP periódico também reutiliza o acumulador, mantendo seus reinícios pela origem do dataset.

`tests/test_indicator_reuse.py` compara 106 configurações com resultados congelados antes da refatoração, registrados em `tests/fixtures/indicator_reuse_reference.json`, com o commit de origem. São 1.230 candles reais e 120 candles sintéticos com volumes zero, extremos decimais, dias parciais e passagem de ano. O teste também confere o catálogo público completo, leituras repetidas, causalidade por prefixo e rejeição de lacunas. Para executar:

```bash
uv run pytest tests/test_indicator_reuse.py tests/test_calendar_variants.py tests/test_context_components.py tests/test_trend_components.py -q
```

### Contratos configuráveis — 08/12/2026

O catálogo passa a 142 cálculos com `EMA@3`, `MACD@3`, `DONCHIAN@3`, `TECHNICAL_RATINGS@3` e `ANCHORED_VWAP@3`. Os 137 contratos anteriores conservam seus schemas, defaults e kernels. `configurable_variants.py` seleciona os kernels históricos conforme a inicialização e a janela, compartilha o cálculo de ratings e estende o VWAP com períodos relativos ao primeiro candle do dataset.

EMA/MACD aceitam `initialization: first_close | sma_seed`; Donchian aceita `window: including_current | previous_candles`; ratings aceita `group` e `ma_rules: confirmed_cloud | unshifted_cloud`; VWAP aceita `anchor: dataset_period` com `period_days` além das âncoras anteriores. O grupo `mas` com nuvem sem deslocamento reproduz as saídas de `TECHNICAL_RATINGS_MA@1`. A tabela por timeframes permanece separada.

`tests/test_configurable_variants.py` confere os modos, o snapshot HTTP/worker e a referência anterior à mudança em `tests/fixtures/configurable_legacy_reference.json`. O teste de reuso anterior continua conferindo o catálogo histórico, permitindo os cinco contratos adicionais.

### Normalização das referências persistidas — 08/12/2026

Novas análises enviadas com os 16 identificadores substituídos são convertidas para os contratos canônicos antes da persistência. A normalização fixa os modos históricos e restringe as saídas às originalmente solicitadas. `indicator_normalization` guarda deltas compactos e hashes que permitem reconstruir o pedido original sem duplicar snapshots grandes. Repetições com a mesma chave continuam reconhecendo os registros anteriores, mantendo conflitos quando parâmetros ou saídas diferem.

Para os históricos concluídos, a migração acrescenta uma projeção canônica compacta em `indicator_normalization`, com `scope: historical_projection`. Os snapshots originais, `request_hash`, políticas, metadados e séries permanecem inalterados. Antes de escrever, ela compara as saídas antigas e canônicas com cada candle publicado da tentativa válida, verifica o hash do dataset e exige cobertura exata. Tarefas não concluídas são ignoradas; divergências são reportadas sem alteração do registro. A escrita usa comparação de estado para recusar mudanças concorrentes.

A auditoria é o comportamento padrão. Execute na pasta da API, usando seu `.env`:

```bash
uv run python scripts/migrate_indicator_references.py --report /tmp/indicator-audit.json
uv run python scripts/migrate_indicator_references.py --apply --report /tmp/indicator-migration.json
```

A repetição é idempotente e verifica os hashes da proveniência já existente. Para remover somente as projeções históricas desta versão, preservando o snapshot original e as normalizações de novas gravações:

```bash
uv run python scripts/migrate_indicator_references.py --rollback
```

`project_request` reconstrói a representação canônica de um histórico; `restore_request` reconstrói o pedido original de uma nova gravação normalizada. Ambos validam os hashes. A migração mantém os snapshots; os identificadores antigos são aceitos pelos aliases do resolvedor, sem registros independentes no catálogo.

### Catálogo canônico e aliases — 08/12/2026

O catálogo contém **126 registros de cálculo**. Os 16 registros substituídos foram removidos dos registradores e convertidos na tabela `candlelab/domain/indicators/aliases.py`. Essa tabela reúne o destino, o schema de entrada antigo, os parâmetros fixados e, quando necessário, uma política de execução compatível. O resolvedor cria uma visão temporária do contrato antigo e encaminha o cálculo ao núcleo canônico, projetando somente as saídas originais.

`GET /api/v1/indicators` usa `contract_version: INDICATORS@2`, lista somente os 126 registros e publica `aliases` como mapa de nome antigo para destino. `GET /api/v1/indicators/{indicator_id}` descreve um registro ou alias sob demanda. Essa descrição permite editar seleções históricas e exportar seus parâmetros sem recolocar os aliases no catálogo. Os aliases mantêm a validação estrita dos schemas antigos; opções novas são aceitas somente nos contratos canônicos.

As políticas pequenas de compatibilidade preservam a soma da janela do Ribbon antigo, os pesos unitários do TWAP diário, os relógios permissivos dos VWAPs antigos e o cálculo MAs-only. Leitores correntes de Ribbon, ratings, MACD e canais usam referências canônicas explícitas; a definição histórica da estratégia Technical Ratings @1 continua usando o alias MAs-only. Nenhum snapshot ou resultado persistido é reescrito por essa mudança.

O exportador `scripts/export_report_demo_catalog.py` gera o catálogo canônico e as descrições de compatibilidade da demonstração a partir do mesmo resolvedor. Testes verificam a ausência dos 16 nomes no registro, seus schemas e saídas históricos, os dados congelados anteriores, o novo contrato HTTP, as estratégias e a edição de aliases sob demanda.


### Núcleos matemáticos compartilhados

`candlelab/domain/indicators/kernels.py` concentra as reduções de janela, as recorrências SMA/EMA e Wilder, a diferença entre EMAs, o MACD, os canais de preço, o desvio padrão populacional, o True Range, RSI, ROC e os momentos/projeções de regressão linear. As classes históricas delegam a esses núcleos, e os contratos configuráveis selecionam as mesmas políticas. O cálculo MACD e a montagem do histograma têm uma implementação compartilhada; canais com e sem o candle atual reutilizam as mesmas reduções.

As políticas preservam a inicialização por média simples ou primeira observação, o contexto Decimal usado para calcular o coeficiente exponencial, a ordem de adição/remoção na soma incremental, a redução completa da janela e o comportamento de valores ausentes. Esses modos mantêm os resultados anteriores sem duplicar as fórmulas. O catálogo, os aliases e os snapshots persistidos não mudam.

Wilder e ContiguousWilder usam uma única recorrência, preservando respectivamente a soma incremental da semente e a janela contígua reiniciada após valores ausentes. Klinger reutiliza o núcleo MACD sobre sua força de volume; Chaikin reutiliza a diferença entre EMAs sobre a linha de acumulação/distribuição. Bands e PopulationDeviation compartilham a fórmula centrada do desvio populacional. Volatility e TrueRange compartilham a amplitude contra o fechamento anterior, mantendo em seus adaptadores a inclusão ou exclusão do primeiro candle.

`tests/test_shared_kernels.py` compara 444 cenários com hashes congelados antes da refatoração, incluindo períodos curtos, aquecimento, valores ausentes e contextos Decimal diferentes entre construção e atualização. Também congela o catálogo e as descrições dos aliases.

`tests/test_statistical_kernels.py` acrescenta 360 cenários congelados anteriores à unificação de Wilder, desvio, diferença de EMAs e True Range, além de 24 séries do grafo sobre candles reais e casos extremos. As referências incluem diferentes contextos Decimal, aquecimento, valores ausentes e recuperação após erros.

RSI e SeriesRSI compartilham variações de preço, separação de ganhos/perdas e normalização. A semente incremental do RSI original e a janela contígua de SeriesRSI permanecem explícitas; ambos reutilizam a mesma recorrência Wilder. ROCSeries e PriorWindow usam RateOfChange com atualização antes ou depois da avaliação, preservando inclusive a recuperação após entradas inválidas. LinearWindow e RegressionChannel compartilham média, produto cruzado centrado e projeção; cada adaptador mantém a fórmula da variância das coordenadas e o momento original de seu arredondamento.

`tests/test_momentum_regression_kernels.py` congela 700 cenários anteriores à refatoração e 26 séries do grafo, incluindo RSI, ROC, LSMA, correlação temporal, canal de regressão, Connors RSI, Coppock e KST. Há casos constantes, reversões, dados ausentes, períodos curtos e contextos Decimal distintos na construção e atualização.


### Auditoria abrangente de reuso dos indicadores

A revisão dos 46 módulos de indicadores consolidou os cálculos direcionais e DX, estatísticas de correlação, seleção de fontes OHLC, retorno percentual, posição estocástica, janelas de média e produtos ponderados nos núcleos compartilhados. DMI/ADX mantêm suas diferenças de primeiro candle, aquecimento, valores nulos e representação dos zeros. As correlações preservam a ordem dos produtos, potência versus multiplicação, escala e limitação das saídas. Retornos percentuais mantêm a ordem da multiplicação por 100.

`tests/test_indicator_catalog_reuse.py` compara 852 cenários congelados antes dessa revisão: todos os 126 registros canônicos e 16 aliases, sobre candles reais e casos extremos, com três precisões de construção. Os snapshots de comparação e de breadth são explícitos e sincronizados; nenhum cenário depende de erros de cobertura para passar. Os testes dos núcleos também cobrem valores ausentes e diferentes precisões de atualização.

Execute `python scripts/audit_indicator_reuse.py` para repetir a checagem estrutural dos cálculos entre módulos. Ela normaliza nomes locais e procura subárvores com pelo menos 20 nós e três operações aritméticas, preservando atributos, constantes e ordem dos operadores. A revisão terminou sem blocos repetidos por esse critério. O relatório estrutural complementa a revisão semântica; não certifica equivalência entre quaisquer duas fórmulas possíveis.

Continuam locais as regras próprias de calendário, confirmação de pivôs, ranking com empates, perfis de volume, agregação e fontes externas. As políticas de cada indicador, a validação dos parâmetros e operações aritméticas isoladas não são registradores ou algoritmos de indicadores duplicados. O catálogo, os aliases e os dados persistidos permanecem preservados.

## Biblioteca de fontes externas

`GET/POST /api/v1/external-sources` lista metadados paginados e cadastra observações de `OPEN_INTEREST@1` ou `ANALYST_PRICE_TARGET@1`. `GET /api/v1/external-sources/{id}` recupera o snapshot completo. As fontes são imutáveis, persistem no MongoDB e são deduplicadas por identidade e conteúdo normalizado. A criação da análise continua recebendo `source` e `snapshot_json`, congelando os dados utilizados.

`POST /api/v1/external-sources/open-interest/binance` aceita `symbol`, `period`, `start_time_ms` e `end_time_ms`, consulta Binance USD-M Futures e cadastra as observações. O histórico de aquisição está limitado aos últimos 30 dias; arquivos históricos podem ser importados. OI não é convertido de candles Spot.

`POST /api/v1/external-sources/analyst-mock` aceita `dataset_id` e `currency`. Configure `CANDLELAB_ANALYST_MOCK_URL` com a rota do Mockoon de exemplo. O adaptador marca toda resposta como `MOCK_PRICE_TARGET@1`, valida e cadastra a fonte fictícia. Sem configuração, retorna erro 503 explícito. Veja [o ambiente Mockoon e o contrato do indicador](../candlelab-web/docs/analyst_price_target_v0.4.0.md).

`POST /api/v1/external-sources/open-interest/mockoon` aceita `dataset_id` e consulta o exemplo Mockoon configurado por `CANDLELAB_OPEN_INTEREST_MOCK_URL`. As observações ficam identificadas como `MOCK_OPEN_INTEREST@1`, com diagnóstico explícito no processamento, e não usam a limitação histórica da Binance real. Veja [o ambiente e o contrato do indicador](../candlelab-web/docs/open_interest_v0.4.0.md).


## Estratégias canônicas e compatibilidade — 09/12/2026

O catálogo contém **56 estratégias/componentes canônicos** e **oito aliases de compatibilidade**, que preservam os 64 contratos anteriores. `TV_BOLLINGER_DIRECTED_STOP@1` aponta para `TV_BOLLINGER_STOP@1`; o schema antigo continua exigindo `direction=1`. `TV_PRICE_CHANNEL@1` aponta para `TV_CHANNEL_BREAKOUT@1`, preservando os defaults antigos de janela 20 e tick zero. Os defaults canônicos de Channel Breakout continuam sendo 5 e 0,01. As cinco famílias de regras corrigidas e Technical Ratings agora publicam somente @2. Os seis IDs @1 adicionais são aliases que fixam suas regras históricas; não são substituições automáticas das regras antigas pelas corrigidas.

`GET /api/v1/strategies` publica `STRATEGIES@2`, com `items` canônicos e `aliases` separados. `GET /api/v1/strategies/{strategy_id}` descreve cada contrato, inclusive antigo. Novos seletores mostram somente os canônicos; configurações, processamentos, detalhes e exportações resolvem descrições antigas sob demanda. A compatibilidade com APIs anteriores permanece disponível.

Os aliases compartilham os cálculos e planejadores canônicos, mantendo seus schemas e os rótulos históricos dos eventos. Os IDs de processamentos e configurações salvos não são reescritos; a idempotência das solicitações antigas permanece preservada. As cinco famílias de regras corrigidas e Technical Ratings têm somente o registro @2; os contratos @1 são aliases com políticas históricas fixas. Estratégias legadas e do relatório com diferenças de aquecimento e validação mantêm suas identidades.

Predicados de cruzamento, sinais de recuperação RSI, contadores de confirmações e leitura de features são compartilhados em `strategy_rules.py`; o ramo repetido de `grid_orders` foi removido. A referência anterior à unificação congela 64 descrições e 146 execuções completas, incluindo sinais, ordens, preços, custos, patrimônio, ledger, motivos, políticas e metadados. `scripts/audit_strategy_reuse.py` da API verifica os registros canônicos e os aliases. O modo demo continua ilustrativo, sem motor financeiro no navegador.


A revisão dos cálculos de risco e execução compartilha trailing ATR, níveis percentuais, pico/drawdown, arredondamento de quantidades, slippage, orçamento, cobertura da perna vendida, votação e o envelope dos eventos. Contextos numéricos, relógios e prioridades continuam nos chamadores. `scripts/audit_strategy_logic.py` procura expressões e pares de instruções repetidos em 26 módulos, por critérios AST explícitos; `scripts/audit_strategy_reuse.py` verifica o catálogo. As 240 execuções congeladas adicionais em `tests/fixtures/execution_rule_reuse_reference.json` preservam resultados completos antes da extração. Esse teste se soma às 146 referências anteriores, que não foram regeneradas.


### Coleta de fontes Scalping — Binance Spot e Mockoon

O modal de Scalping pode iniciar uma coleta limitada de dados públicos ou carregar observações já coletadas. `POST /api/v1/external-sources/scalping/collection` aceita `symbol`, `mode` (`official`/`mock`) e `duration_seconds` de 120 a 3600, com padrão 180. GET no mesmo endpoint consulta o estado; POST em `/collection/stop` interrompe a coleta. `/external-sources/scalping/coverage?dataset_id=ID&mode=official` consulta a cobertura exata, e POST em `/external-sources/scalping/spot` publica a fonte para `dataset_id`/`mode`. A ausência de cobertura retorna 422; nenhuma abertura histórica é preenchida com dados atuais.

O coletor usa snapshot REST, buffer de depth, aggTrades paginados e os três streams nativos. A metodologia versionada `SPOT_TOP_BOOK_FLOW60S@1` produz fluxo por volume agressor nos 60 segundos anteriores e capacidade estimada pela menor quantidade no topo dos dois lados. Há aquecimento de 60 segundos, verificação de sequência, descarte de observações indisponíveis/antigas, ressincronização e persistência imutável das aberturas de minuto. Coletas ativas são limitadas e encerradas no shutdown; o histórico persiste no MongoDB. Fontes oficiais/mock e identidades de endpoints permanecem isoladas.

Instale as dependências com `uv sync --frozen` ou reconstrua a imagem Docker. A opção oficial não exige credenciais. Para o mock integrado, configure `CANDLELAB_SCALPING_SPOT_MOCK_REST_URL=http://127.0.0.1:3003` e `CANDLELAB_SCALPING_SPOT_MOCK_WS_URL=ws://127.0.0.1:3003`, usando host acessível pelo contêiner quando necessário. A reprodução histórica do tutorial é fornecida pelo servidor de replay REST/WebSocket em `candlelab-docs/scripts/serve-scalping-spot-replay.py`. Consulte [configuração e metodologia](../candlelab-web/docs/scalping_mockoon.md).

### Coleta de fontes Arbitragem — Binance + OKX e Mockoon

`ARBITRAGE@1` oferece consultas a dois mercados reais (Binance Spot A e OKX Spot B) ou replay sintético HTTP/WebSocket no Mockoon. O replay do tutorial 08 usa `arbitragem-data-03.json` para reproduzir uma operação: compra a 94914.25 e venda a 95244.25, em 13/01/2026 02h UTC. As rotas `/external-sources/arbitrage/collection`, `/collection/stop`, `/coverage` e `/spot` seguem o fluxo do Scalping com observações isoladas. Configure `CANDLELAB_ARBITRAGE_MOCK_REST_URL` e `CANDLELAB_ARBITRAGE_MOCK_WS_URL` para a porta 3004; a fonte oficial usa endpoints fixos de produção. Consulte o [guia de configuração, metodologia e resultados](docs/arbitragem_mockoon.md).

### Biblioteca de fontes Market Making

`POST /api/v1/external-sources` também aceita `indicator_id="MARKET_MAKING@1"`, com `symbol`, `currency`, `name`, `source` e `snapshot_json`. O snapshot contém `open_time_ms`, `bid`, `ask`, `capacity_base`, `maker_buy_filled` e `maker_sell_filled`. As confirmações são booleanos estritos e indicam execução das ordens cotadas no fechamento anterior. A biblioteca valida estrutura, ordem temporal e limite de 8 MiB; o processamento exige cobertura exata dos candles. A origem informada no upload não é verificada automaticamente como evidência de execução.

`POST /api/v1/external-sources/market-making/mockoon` aceita `dataset_id` e consulta o exemplo 10 por HTTP (`myTrades`, `bookTicker`, manifesto) e WebSocket (`executionReport`). O snapshot é reconstruído e validado antes da publicação na biblioteca. Configure `CANDLELAB_MARKET_MAKING_MOCK_REST_URL=http://127.0.0.1:3005` e `CANDLELAB_MARKET_MAKING_MOCK_WS_URL=ws://127.0.0.1:3005`; reinicie/recrie o serviço da API. As variáveis são repassadas pelo Docker Compose. A fonte é sintética e não acessa conta real. Consulte o [guia de Market Making 10](../candlelab-docs/docs/market_making_mockoon.md).

### Fontes de Pairs Trading — Binance oficial e Mockoon

`POST /api/v1/external-sources/pairs-trading/binance` consulta candles ETHUSDT reais encerrados da Binance pública, com paginação e cobertura exata do dataset BTCUSDT. `POST /api/v1/external-sources/pairs-trading/mockoon` consulta o replay do exemplo 11 por HTTP e WebSocket e valida o hash antes de publicar. Ambas recebem `dataset_id` e retornam uma fonte `PAIRS_TRADING@1` da biblioteca, com `open_time_ms`, `eth_price` e `eth_close`. A fonte oficial usa somente HTTP histórico e não exige chave de API. Para o mock, configure `CANDLELAB_PAIRS_TRADING_MOCK_REST_URL=http://127.0.0.1:3006` e `CANDLELAB_PAIRS_TRADING_MOCK_WS_URL=ws://127.0.0.1:3006`; as variáveis são repassadas pelo Compose. Veja o [guia de configuração, curl e resultados](../candlelab-docs/docs/pairs_trading_mockoon.md).


### Fontes de Machine Learning — Mockoon

`POST /api/v1/external-sources/machine-learning/mockoon` recebe `dataset_id`, consulta previsões sintéticas do exemplo 12 por HTTP e confere cada observação via WebSocket antes de publicar na biblioteca. A fonte `MACHINE_LEARNING@1` preserva `probability`, `trained_until_ms` e `model_id` por abertura; o modelo do replay é explicitamente não treinado. Configure `CANDLELAB_MACHINE_LEARNING_MOCK_REST_URL=http://127.0.0.1:3007` e `CANDLELAB_MACHINE_LEARNING_MOCK_WS_URL=ws://127.0.0.1:3007`; ambas são repassadas pelo Compose. A biblioteca também aceita importação JSON. A opção oficial do formulário apresenta os requisitos e fica desativada até existir um provedor de previsões integrado. Consulte o [guia com comandos, curl e resultados](../candlelab-docs/docs/machine_learning_mockoon.md).


### Fontes de Momentum Ranking — Binance oficial e Mockoon

`POST /api/v1/external-sources/momentum-ranking/binance` recebe `dataset_id`, `roc_period` (padrão 5) e `liquidity_period` (padrão 20). Consulta candles reais BTCUSDT/ETHUSDT com aquecimento e paginação; calcula ROC de fechamentos e soma de volumes em USDT, usando somente candles anteriores à abertura da observação. Não exige credenciais. `POST /api/v1/external-sources/momentum-ranking/mockoon` recebe `dataset_id`, consulta o universo sintético do exemplo 18 por HTTP/WebSocket e valida manifesto/hash antes de publicar. Ambas retornam uma fonte `MOMENTUM_RANKING@2`; a biblioteca também aceita importação JSON. Configure `CANDLELAB_MOMENTUM_RANKING_MOCK_REST_URL=http://127.0.0.1:3008` e `CANDLELAB_MOMENTUM_RANKING_MOCK_WS_URL=ws://127.0.0.1:3008`, repassadas pelo Compose. Consulte o [guia com metodologia, curl e resultado em @2](../candlelab-docs/docs/momentum_ranking_mockoon.md).


Os snapshots da biblioteca `MOMENTUM_RANKING@2` também podem preencher `parameters.auxiliary_json` do membro `RANKING_CONFIRMATION@2` nas combinações, com o nome em `auxiliary_filename`. As rotas oficiais/Mockoon e as variáveis de ranking existentes são reutilizadas. O motor valida cobertura e instrumento antes de enfileirar e preserva os snapshots de grupos internos. O componente continua filtrando compras, sem gerar venda por perda de elegibilidade.


`GET /api/v1/external-sources/scalping/replay-context` consulta o manifesto do mock configurado e retorna os metadados validados de `SCALPING_07` para preencher a configuração personalizada sem sessão. O resultado inclui símbolo, intervalo, primeira/última abertura e quantidade de observações; um mock ao vivo sem replay retorna `available=false`. A consulta não inicia coleta nem publica fontes. São usadas as variáveis de Scalping existentes.


`GET /api/v1/external-sources/arbitrage/replay-context` fornece o período validado do replay `ARBITRAGE_08` para as configurações personalizadas, reutilizando as variáveis de Arbitragem existentes. O validador é específico de Arbitragem e rejeita manifestos de Scalping. A consulta de metadados não inicia coleta nem publica fontes; aquisição e cobertura continuam nas rotas existentes.

`GET /api/v1/external-sources/market-making/replay-context` retorna símbolo, intervalo, período e quantidade de observações do manifesto validado `MARKET_MAKING_10`, para preencher configurações personalizadas sem sessão. Reutiliza as variáveis de Market Making existentes e consulta somente `/v1/mock-info`, sem abrir WebSocket, acessar execuções de conta ou publicar fontes. Protocolo, parâmetros, ordens e aberturas são validados antes da resposta. A aquisição HTTP/WebSocket continua na rota Mockoon existente; a integração autenticada à conta Binance ainda não foi implementada.

`GET /api/v1/external-sources/pairs-trading/replay-context` fornece metadados validados do manifesto `PAIRS_TRADING_11` para preencher configurações personalizadas: referência BTCUSDT, auxiliar ETHUSDT, intervalo 1h, primeira/última abertura e quantidade. Consulta somente `/v1/mock-info`, sem buscar candles, abrir WebSocket ou publicar fontes; a aquisição mantém a verificação do hash e a comparação HTTP/WebSocket existentes. Reutiliza as variáveis de Pairs Trading. As rotas `/pairs-trading/binance` (candles reais encerrados por HTTP público) e `/pairs-trading/mockoon` continuam recebendo apenas `dataset_id`. Veja o [guia](../candlelab-docs/docs/pairs_trading_mockoon.md#nova-configuração-personalizada).

`GET /api/v1/external-sources/machine-learning/replay-context` consulta somente `/v1/mock-info` e retorna símbolo BTCUSDT, intervalo 1h, período e quantidade do manifesto validado `MACHINE_LEARNING_12`. Valida protocolo, fixture, modelo sintético, formato do hash e 66 aberturas horárias. A leitura não busca previsões, abre WebSocket ou publica fontes; a aquisição HTTP/WebSocket existente continua validando as observações e o hash. Reutiliza as variáveis de Machine Learning. O provedor oficial de previsões permanece sem integração, com requisitos informativos no web. Veja o [guia](../candlelab-docs/docs/machine_learning_mockoon.md#nova-configuração-personalizada).


## Contrato de sinais secundários @4 — 31/12/2026

Sem reação rápida, novos processamentos usam `SECONDARY_SIGNALS@4`. Os contratos `@1`, `@2` e `@3`
continuam reproduzíveis; não há migração nem reescrita dos resultados salvos.

- A pausa é o intervalo mínimo entre **compras executadas**, contado no tempo do
  intervalo secundário. O limite exato é permitido: 12 candles de 5m equivalem a
  60 minutos entre compras. Cancelamentos, gatilhos não alcançados e rejeições
  não iniciam nem reiniciam a pausa.
- Adições de posição são permitidas somente quando a estratégia declara essa
  capacidade (Greedy e DCA), respeitando caixa, orçamento e limites de risco.
  Sinais repetidos ainda não duplicam uma intenção já pendente.
- A identidade do pivô é congelada na ordem aceita. Com posição aberta, o pivô
  de saída fica elegível até o preenchimento, inclusive após expiração de uma
  ordem sem gatilho na abertura. Enquanto em caixa, permanece a regra nativa de
  invalidação do pivô de venda por toque. Saídas de risco atualizam a posição
  sem consumir o pivô de uma ordem de estratégia diferente.
- Sinais e saídas de risco continuam aguardando a próxima abertura principal.
  Stops exigem que essa abertura satisfaça o gatilho; não se usa o extremo futuro
  do candle principal. A liquidação final usa a última abertura principal.
- O alinhamento converte somente o aquecimento explícito. Períodos de médias,
  ATR e outros indicadores continuam contando candles da fonte escolhida.
- A cobertura e o OHLC agregado continuam obrigatórios. O volume base agregado
  também é validado, com tolerância absoluta de `0.00000001` por candle principal.

O resumo mantém `max_drawdown_pct` nos fechamentos secundários e inclui, para
`@4`, `max_drawdown_primary_pct` nos fechamentos principais. A série `equity`
continua adequada ao gráfico principal. A série completa é preservada em
`GET /api/v1/runs/{id}/series?kind=equity_secondary`, com a paginação usual.
O resumo financeiro permite baixar essa curva em CSV, sem arredondar os valores.
O histórico e o PDF descrevem a liquidação conforme a resolução efetiva do evento.

As novas regras podem mudar trades, exposição e lucro. Repetir comparações
relevantes em novas execuções, preservando os snapshots antigos; maior lucro em
uma grade histórica não comprova estabilidade nem rentabilidade futura.


## Reação rápida opcional nos candles secundários

Em **Novo processamento → Intervalos dos sinais e das execuções**, a opção
**Executar na próxima abertura secundária (reação rápida)** começa desmarcada.
Ela fica disponível após habilitar os sinais secundários e selecionar uma fonte.

- Desmarcada: `SECONDARY_SIGNALS@4`, execução na próxima abertura principal.
- Marcada: `SECONDARY_SIGNALS@5` + `SECONDARY_NEXT_OPEN@1`, execução na próxima
  abertura secundária, inclusive saídas de risco agendadas após o fechamento.
- O contexto usa somente candles principais fechados e o aquecimento alinhado
  continua baseado no intervalo principal. Os períodos dos indicadores continuam
  no secundário.
- Quando solicitada, a liquidação final do modo rápido usa a última abertura
  secundária e bloqueia novas entradas nessa janela. Isso também vale para o
  perfil comum e recortes trimestrais.
- Stop/limit precisa satisfazer a condição nessa abertura; não há preenchimento
  intrabar nem criação de uma abertura futura inexistente.

Na API, envie `secondary_signals.execute_on_secondary: true`. Ausência ou `false`
mantém o contrato padrão e o campo falso é omitido do snapshot, preservando a
representação anterior. O relógio e o contrato entram na configuração imutável
por processamento e distinguem pedidos idempotentes. Resultados @1–@4 não são
convertidos para o modo rápido. Detalhes, PDF e curva detalhada preservam o relógio
selecionado. O modo rápido pode melhorar ou piorar retorno, drawdown e custos.
