# Entrega consolidada 0.4.0

Estado atual: [fechamento das pendências 0.4.0](fechamento_pendencias_v0.4.0.md).

Entrega inicial: 26/11/2026. Catálogo e reuso atualizados em 09/12/2026. O [relatório consolidado com 127 fichas, 23 estratégias, divergências e evidências](../../candlelab-docs/docs/) substitui contagens e listas de pendências históricas desta versão.

Catálogo atual: **126 cálculos canônicos e 16 aliases de indicadores; 56 estratégias/componentes canônicos e oito aliases de estratégias**. As 127 fichas têm suporte específico; **Price Target tem contrato de importação, mas o pacote ainda não contém consenso real de analistas**. Não há certificação de equivalência integral com algoritmos proprietários.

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


## Estratégias canônicas e compatibilidade — 09/12/2026

O catálogo contém **56 estratégias/componentes canônicos** e **oito aliases de compatibilidade**, que preservam os 64 contratos anteriores. `TV_BOLLINGER_DIRECTED_STOP@1` aponta para `TV_BOLLINGER_STOP@1`; o schema antigo continua exigindo `direction=1`. `TV_PRICE_CHANNEL@1` aponta para `TV_CHANNEL_BREAKOUT@1`, preservando os defaults antigos de janela 20 e tick zero. Os defaults canônicos de Channel Breakout continuam sendo 5 e 0,01.

`GET /api/v1/strategies` publica `STRATEGIES@2`, com `items` canônicos e `aliases` separados. `GET /api/v1/strategies/{strategy_id}` descreve cada contrato, inclusive antigo. Novos seletores mostram somente os canônicos; configurações, processamentos, detalhes e exportações resolvem descrições antigas sob demanda. A compatibilidade com APIs anteriores permanece disponível.

Os aliases compartilham os cálculos e planejadores canônicos, mantendo seus schemas e os rótulos históricos dos eventos. Os IDs de processamentos e configurações salvos não são reescritos; a idempotência das solicitações antigas permanece preservada. As cinco famílias de regras corrigidas e Technical Ratings têm somente o registro @2; os contratos @1 são aliases com políticas históricas fixas. Estratégias legadas e do relatório com diferenças de aquecimento e validação mantêm suas identidades.

Predicados de cruzamento e leitura de features passaram a ser compartilhados em `strategy_rules.py`; o ramo repetido de `grid_orders` foi removido. A referência anterior à unificação congela 64 descrições e 146 execuções completas, incluindo sinais, ordens, preços, custos, patrimônio, ledger, motivos, políticas e metadados. `scripts/audit_strategy_reuse.py` da API verifica os registros canônicos e os aliases. O modo demo continua ilustrativo, sem motor financeiro no navegador.

As cinco famílias de regras corrigidas e Technical Ratings publicam somente @2; os seis IDs @1 são aliases com políticas históricas fixadas, preservando schemas, componentes, sinais e idempotência. As oito compatibilidades não são registros adicionais no catálogo.


A consolidação dos cálculos de risco e execução passou na suíte completa com **4.826 testes aprovados e 19 ignorados**, além de **17 integrações reais MongoDB/Redis** em bancos temporários isolados. Foram preservadas exatamente 240 execuções adicionais congeladas antes da extração e as 146 referências financeiras anteriores. A auditoria estrutural revisou 26 módulos sem blocos repetidos pelos critérios publicados; eventos, ordens, custos, relógios e políticas históricas permanecem preservados.
