# Tendências, stops de referência e sessões UTC — 0.4.0

Registro histórico desta etapa. Estado atual: [104 cálculos e contexto causal](contexto_causal_v0.4.0.md).

Atualizado em 25/11/2026. Acrescentados **14 registros**, de **84 para 98 cálculos**. Permanecem **62 estratégias/componentes** e executores específicos para as **23 fichas de estratégias**. Registros incluem versões e variantes; isso não significa 98 fichas concluídas entre os 127 indicadores.

Todos os registros novos estão disponíveis na análise independente: catálogo, parâmetros por schema, seleção de saídas, snapshots, worker, persistência, gráficos e CSV/JSON completos. Não foram incorporados automaticamente às regras de trading. Versão mantida em 0.4.0, sem dependências novas e sem alterar os identificadores anteriores.

## Correspondência e convenções

| Ficha | Registro novo | Cálculo e defaults | Limite da equivalência |
| --- | --- | --- | --- |
| 006 — Average Daily Range | `DAILY_ADR@1` | Média das amplitudes H−L de cinco dias UTC anteriores completos. | Não é ATR nem média móvel de candles intradiários; exclui o dia em formação. |
| 022 — BBTrend | `BBTREND@1` | Bandas populacionais20/50, dois desvios; 100×(abs(Lcurto−Llongo)−abs(Ucurto−Ulongo))/SMAcurta. | Adota fórmula do anexo e bandas locais; não garante todas as opções visuais nativas. |
| 023 — CCI Woodies | `WOODIES_CCI@1` | Dois CCIs de preço típico, principal14 e turbo6. | **Parcial:** componentes numéricos; sem padrões, cores e sistema de sinais Woodies. |
| 026 — Chande Kroll Stop | `CHANDE_KROLL@1` | Extremos10, ATR Wilder10×1; segunda janela9 de máximo do stop comprado e mínimo do vendido. | Referências calculadas; não executa proteção de posição. |
| 028 — Chandelier Exit | `CHANDELIER_EXIT@1` | Máximo22−3×ATR22 e mínimo22+3×ATR22, incluindo a barra atual. | Linhas brutas do anexo; sem ratchet de posição, ordens ou viradas automáticas. |
| 078 — Pivot Points Standard | `PIVOTS_STANDARD@1` | P=(H+L+C)/3 do dia UTC anterior; R1=2P−L; S1=2P−H. | **Parcial:** apenas pivôs tradicionais P/R1/S1, diários UTC; sem outros métodos, níveis e periodicidades. |
| 080 — VWAP | `ANCHORED_VWAP@1` | Soma(HLC3×volume-base)/soma(volume-base), desde a primeira barra do dataset. | Âncora fixa no início; não cobre todas as fontes/âncoras configuráveis do produto nativo. |
| 081 — Price Momentum Oscillator | `PMO@1` | ROC1; filtro alfa2/35; ×10; filtro alfa2/20; sinal EMA10 convencional. | Filtros começam no primeiro valor válido; não usam alfa2/(período+1) nos dois filtros PMO. |
| 085 — Pring Special K | `SPECIAL_K@1` | Soma ponderada de 12 ROCs suavizados; sinal SMA100 seguida de SMA100. | Histórico longo obrigatório; sem soma parcial durante aquecimento. |
| 097 — Rob Booker Ghost Pivots | `DEVELOPING_PIVOT@1` | (Máximo observado do dia UTC+mínimo observado+fechamento atual)/3. | **Aproximação ilustrativa:** reproduz a projeção do anexo revisado; não implementa o sistema completo Rob Booker Ghost Pivots. |
| 109 — TWAP | `DAILY_TWAP@1` | Média cumulativa de OHLC4 observado no dia UTC; reinício à meia-noite. | Candles uniformes; sem períodos/âncoras alternativos ou preços de negócios intrabar. |
| 118 — Volatility Stop | `VOLATILITY_STOP@1` | ATR Wilder20×2; extremos de fechamento desde a reversão; linha causal com reinício ao trocar direção. | Referência de fechamento; não determina preço/horário de execução de ordens intrabar. |
| 122 — VWAP Auto Anchored | `VWAP_PERIODIC@1` | VWAP de HLC3/volume-base em períodos de três dias desde a primeira abertura do dataset. | **Parcial:** modo periódico; sem seleção automática por extremos/eventos, calendário ou resultados corporativos. |
| 124 — Williams Alligator | `WILLIAMS_ALLIGATOR@1` | Wilder de HL2 em13/8/5 barras, deslocados positivamente8/5/3 barras. | Valores atrasados causais nas barras existentes; sem extensão gráfica além da última barra ou regras visuais nativas. |

As correspondências se referem ao relatório e aos anexos locais. Igualdade com esses anexos não prova paridade com todos os modos do TradingView. As limitações das fichas023/078/097/122 permanecem explícitas mesmo com um registro disponível no catálogo.

## Aquecimento e estados

BBTrend exige as bandas longa e curta completas; Woodies publica cada CCI com seu próprio aquecimento e mantém ausência quando o desvio absoluto médio é zero. Os stops de extremos exigem tanto a janela H/L quanto o ATR; Kroll exige ainda a segunda janela. ATR conserva primeiro TR=H−L, semente SMA e atualização Wilder.

PMO tem primeira variação ausente; começa no primeiro ROC disponível e usa sementes no primeiro valor válido. Os dois períodos personalizados são inteiros ≥2 para que alfa≤1; o sinal convencional admite período1.

Special K usa as tuplas (ROC, SMA, peso): `(10,10,1)`, `(15,10,2)`, `(20,10,3)`, `(30,15,4)`, `(40,50,1)`, `(65,65,2)`, `(75,75,3)`, `(100,100,4)`, `(195,130,1)`, `(265,130,2)`, `(390,130,3)`, `(530,195,4)`. Com defaults, o primeiro valor surge no índice 724 e o primeiro sinal no 922, contando a primeira barra como índice0. Não se inventa histórico anterior à amostra.

Alligator semeia cada Wilder com a SMA completa de HL2 e aplica o atraso depois da média. Os primeiros valores aparecem nos índices 20/12/7 para mandíbula/dentes/lábios. Deslocamento zero é aceito; valores negativos e booleanos são rejeitados. Não há backfill.

Volatility Stop inicia em alta no primeiro ATR válido, com linha C−multiplicador×ATR. Em alta usa máximo da linha anterior e do maior fechamento−distância; em baixa usa mínimo da linha e do menor fechamento+distância. Se C≥candidata a direção é de alta; ao mudar direção, ambos os extremos reiniciam no fechamento atual e a linha reinicia em C±distância. A análise permanece sem eventos, ordens, ledger, patrimônio ou resumo financeiro.

## Sessões UTC e volume

A sessão diária compartilha um relógio que exige candles contíguos, de duração uniforme, alinhados à grade UTC, cuja duração divide 24h. ADR e pivôs só recebem um dia encerrado quando todas as barras entre 00:00 e 23:59:59.999 foram observadas. O primeiro dia parcial é descartado como referência. ADR só publica após a quantidade configurada de dias completos e mantém o resultado constante no dia atual; pivôs só usam o dia anterior completo. Nenhum deles lê a máxima, mínima ou fechamento futuros do dia em formação.

TWAP e pivô em formação podem iniciar no primeiro dia parcial, usando somente as barras efetivamente recebidas. Reiniciam à meia-noite UTC. TWAP dá pesos iguais a OHLC4 porque as barras têm igual duração. O pivô em formação muda quando os extremos observados ou o fechamento mudam.

VWAP inicial acumula o dataset inteiro; o periódico reinicia após N×24h **desde a abertura da primeira barra**, inclusive se ela não for meia-noite. Não se ancora ao epoch nem ao calendário. A referência documental de três dias/72 barras horárias é preservada para o dataset horário; outras durações continuam representando três dias, não72 barras. Soma de volume zero produz ausência; barras sem volume não alteram um acumulado já válido. A fonte HLC3×volume-base é uma aproximação de preço típico, distinta da razão volume financeiro/volume-base dos negócios e da variante diária `VWAP@1` anterior.

## Arquitetura e reutilização

`trend_components.py` concentra parâmetros e cálculos de tendência; `session_components.py` compartilha relógio, sessão diária e acumulador VWAP. `trend_registry.py` concentra registro e apresentação. Bandas, CCI, extremos, ATR, Wilder, ROC, médias móveis e validação Decimal existentes são reaproveitados. O dispatcher de metadados percorre as famílias de apresentação sem duplicar cálculos no frontend. Construtores e atualização usam o contexto Decimal50 do grafo, independentemente da precisão ambiente.

BBTrend é histograma em painel próprio; Woodies, PMO e Special K têm painéis próprios de índice. ADR tem painel próprio em unidade de preço. Stops, médias VWAP/TWAP, pivôs e Alligator ficam no preço. Saídas podem ser selecionadas individualmente. O catálogo demonstrativo é regenerado da API; o modo demo continua exigindo API/worker para processar análises.

## Validação e reprodução

`tests/fixtures/report_trend_reference.json` congela **14 casos independentes em 1.200 candles horários contínuos**, incluindo sinal válido do Special K. A extração lê os anexos, sem importar os novos cálculos; registra hashes SHA-256 de cada anexo e do dataset. Ausências são comparadas exatamente; valores float usam tolerâncias relativa 1e-9/absoluta 1e-8 contra Decimal. A fixture foi reextraída e conferida byte a byte.

```sh
python scripts/export_trend_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_trend_reference.json
```

Testes cobrem anexos, causalidade, isolamento, precisão ambiente, aquecimento longo, deslocamentos, stops calculados manualmente, reversões, descarte de dia parcial, invariância intradiária, passagem à meia-noite, VWAP ancorado e periódico, volume zero, gaps/duração inválida, parâmetros, metadados e HTTP/worker dos 14 registros. A integração real reabre do MongoDB o Alligator com saída restrita e o TWAP, sem séries financeiras.

Regressão final: **1.240 testes da API**, **quatro integrações reais** e **222 testes do frontend** aprovados. Dois testes HTTP antigos opt-in do frontend permanecem ignorados na suíte comum. Ruff, TypeScript, Prettier e builds normal/demo aprovados. Chrome 158 verificou 865 pontos, recarga, desktop/celular e downloads CSV/JSON/PDF. O ensaio também calculou independentemente SMA2, primeira linha dos lábios do Alligator e pivô do dia anterior. Os processos próprios e o banco temporário foram removidos.

[Interface, ensaio em navegador e evidências](../../candlelab-web/docs/).

## Pendências

Demais fichas dos 127; conclusão das equivalências parciais listadas acima e anteriores; pipeline intrabar; fontes externas, multiativos e derivativos; composição de ordens/proteções; políticas financeiras uniformes e sessões trimestrais; visualizações adicionais e painéis completos no PDF; grupo completo de Ratings e revisões versionadas das divergências anteriores. Os novos stops são indicadores de referência, sem novo contrato de execução.
