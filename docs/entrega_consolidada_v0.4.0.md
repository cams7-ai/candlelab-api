# Entrega consolidada 0.4.0

Estado atual: [fechamento das pendências 0.4.0](fechamento_pendencias_v0.4.0.md).

Atualização: 26/11/2026. O [relatório consolidado com 127 fichas, 23 estratégias, divergências e evidências](../../candlelab-docs/docs/) substitui contagens e listas de pendências históricas desta versão.

Catálogo atual: **137 cálculos e 64 estratégias/componentes**. As 127 fichas têm suporte específico; **Price Target tem contrato de importação, mas o pacote ainda não contém consenso real de analistas**. Não há certificação de equivalência integral com algoritmos proprietários.

## API e dados

`AnalysisRequest.dataset_sources` vincula datasets carregados à correlação/amplitude. Snapshots são validados antes da fila e congelados com proveniência. Os indicadores externos expõem `source`/`snapshot_json`; alvo de analistas valida publicação, horizonte, moeda, fornecedor e URL, sem usar projeções antes da publicação. OI continua sendo contexto Futures, nunca OHLCV Spot.

Novos indicadores: `BREADTH_LINE@1`, `BREADTH_RATIO@1`, `BREADTH_CVI@1`, `OPEN_INTEREST@1`, `ANALYST_PRICE_TARGET@1`, `MOON_PHASES@1`, `TECHNICAL_RATINGS@2`, `PIVOTS_STANDARD@2`, `ANCHORED_VWAP@2`, `TWAP@2`, `MA_RIBBON@2` e `CORRELATION@2`.

`TECHNICAL_RATINGS@2`/`TV_TECHNICAL_RATINGS@2`: grupos all/mas/oscillators; 15 médias e 11 osciladores, média dos grupos. Tendência EMA50 explícita. Nuvem Ichimoku formada 26 barras antes, sem dados futuros; @1 mantém a regra histórica não deslocada.

`RunRequest.execution` é opcional e aceita `UNIFORM_SPOT@1`. Defaults: slippage 5bps, min_notional 5, allocation_pct 95, stop_loss_pct/take_profit_pct 0, end_policy liquidate. A comissão pertence à sessão. Uma posição sem pirâmide; o perfil substitui custos/proteções próprios da folha, não os sinais. Contratos multiativos atômicos não usam esse perfil.

`intrabar_dataset_id` deve conter 1m do mesmo símbolo, cobrindo/reconstruindo exatamente o principal. Indicadores decidem no fechamento principal; execução usa minutos seguintes. Dentro de cada minuto, a ambiguidade OHLC tem prioridade conservadora de stop.

`ORDER_COMBINATION@1` exige o perfil comum via HTTP, 2–8 membros em members_json, buy_rule/sell_rule all/any e sinaliza ORDER_CONFLICT para intenções incompatíveis.

`POST /api/v1/sessions/{id}/quarterly-runs`, com Idempotency-Key, cria sessões por trimestre UTC, capital reiniciado e liquidação final; recortes parciais são marcados. Combinações salvas compatíveis são aceitas. Fontes auxiliares agora são recortadas automaticamente, inclusive em combinações salvas/aninhadas; ver o fechamento atual.

## Interface e exportação

Em Nova execução, use a seleção de fontes na análise ou habilite o contrato comum para backtest/intrabarras/trimestres. No gráfico, desenhos retrospectivos e caixas UTC são opcionais; Heikin Ashi transforma somente a apresentação. CSV/JSON mantêm dados causais. O novo PDF da visualização captura o painel atual com desenhos; o PDF financeiro do processamento continua disponível.

## Dependências e validação

Astronomy Engine 2.1.19 fixado em pyproject e locks; sincronize o ambiente Python e reconstrua os serviços em outras instalações. Sem dependência JS nova, migração destrutiva ou deploy automático. Testes, compatibilidade e capturas estão no relatório consolidado. Os 124 contratos antigos de indicadores, 62 de estratégias e 31.000 pontos históricos permaneceram idênticos.
