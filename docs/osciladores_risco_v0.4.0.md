# Osciladores, médias adaptativas e risco de preço — 0.4.0

Registro da etapa de osciladores/médias adaptativas. A [continuação com componentes adicionais](componentes_avancados_v0.4.0.md) atualiza o catálogo para 84 registros e as validações/pendências.

Atualizado em 25/11/2026. Acrescentados **15 registros de cálculo**, elevando o catálogo de **59 para 74 registros**. Permanecem 62 estratégias/componentes e executores específicos para as 23 fichas. Isso não conclui os 127 indicadores: registros e versões não são fichas distintas nem garantia de apresentação idêntica ao TradingView.

Os cálculos novos usam os candles atuais e já participam da análise independente, parâmetros por schema, seleção de saídas, snapshots, gráficos e exportação CSV/JSON. Não foram inseridos automaticamente nas estratégias de trading. Versão mantida em 0.4.0, sem dependências novas.

## Correspondência com o relatório

| Ficha | Registro | Default e convenção |
| --- | --- | --- |
| 030 | `CHOPPINESS@1` | Janela 14; log da soma de True Range / amplitude H-L, dividido por log(14), ×100. |
| 032 | `COPPOCK@1` | ROC14 + ROC11; suavização WMA10. Aplica-se ao intervalo do dataset, sem impor periodicidade mensal. |
| 039 | `EASE_OF_MOVEMENT@1` | Variação de HL2 × amplitude / volume-base ×10.000; SMA14. |
| 044 | `FISHER@1` | Normalização de HL2 em 10 barras; recursão 0,33/0,67, clipping ±0,999; Fisher e sinal anterior. |
| 047 | `HISTORICAL_VOLATILITY@1` | Desvio populacional de 30 retornos logarítmicos; anualização cripto de 365 dias adaptada à duração dos candles. |
| 049 | `CONNORS_RSI@1` | Média de RSI3 de preço, RSI2 da sequência e rank do retorno atual contra 100 retornos anteriores. |
| 051 | `KAMA@1` | Eficiência10; respostas rápida2/lenta30; constante elevada ao quadrado; semente no fechamento da barra de índice 10. |
| 054 | `KST@1` | ROCs10/15/20/30; SMAs10/10/10/15; pesos fixos1/2/3/4; sinal SMA9. |
| 056 | `LSMA@1` | Regressão de 25 fechamentos, avaliada no extremo direito da janela; sem previsão ou deslocamento retrospectivo. |
| 058 | `MASS_INDEX@1` | Soma25 da razão EMA9(H-L) / EMA9(EMA9(H-L)). |
| 111 | `TREND_STRENGTH@1` | Pearson entre 20 fechamentos e o índice das barras da janela; escala −1 a 1. |
| 113 | `TRUE_STRENGTH@1` | Dupla EMA25/13 da variação e de seu módulo; razão ×100; sinal EMA7. |
| 114 | `ULCER_INDEX@1` | Recuo percentual do máximo móvel de 14 fechamentos; raiz da média14 dos recuos ao quadrado. |
| 115 | `ULTIMATE_OSCILLATOR@1` | Pressão compradora / True Range em 7/14/28 barras, pesos4/2/1. |
| 121 | `VORTEX@1` | Somas14 de deslocamentos H-L anterior e L-H anterior, normalizadas pela soma14 do True Range. |

A API publica defaults, limites e títulos dos parâmetros. Janelas são inteiros estritos até 10.000; Choppiness e regressões exigem ao menos duas observações. KAMA exige rápido<lento; Ultimate, curta<intermediária<longa; Coppock, ROC curto<longo; KST exige ROCs crescentes. O fator EOM é string decimal positiva, até 10^12, com limites numéricos existentes.

## Tempo, inicialização e casos degenerados

Todos os resultados são conhecidos no fechamento e permanecem na barra de cálculo. LSMA não projeta o futuro. O índice de tempo usado por Trend Strength é relativo à janela; substituir números absolutos por 0…p−1 preserva a correlação.

- **KAMA:** começa no índice do período, usando o fechamento atual como semente, conforme o anexo. Quando a soma de movimentos é zero, usa eficiência zero e resposta lenta; preços constantes continuam constantes. Essa política evita propagação indefinida de NaN do caso 0/0 do script documental.
- **Fisher:** primeira saída é zero e primeiro sinal é ausente. Enquanto a janela não está completa ou sua amplitude é zero, a normalização adotada é zero; a recursão continua. Esses zeros são parte da convenção do anexo, não preenchimento de dados externos.
- **Connors:** os RSIs têm semente Wilder de diferenças válidas; quando ganho e perda são zero, retornam 50. A sequência aumenta/diminui com a direção e volta a zero em empates. O rank conta somente retornos anteriores **estritamente menores**; empates não recebem meio ponto. Com defaults, o primeiro valor ocorre no índice 101. Em preços inteiramente constantes, os dois RSIs são 50 e o rank é zero: o composto é 100/3, não 50. A convenção é isolada no novo cálculo, sem alterar `RSI@1`.
- **Ulcer:** primeiro máximo móvel no índice13; a segunda janela de 14 recuos só completa no índice26. Mede risco do preço, sem posições, taxas ou curva de patrimônio de estratégia.
- **Vortex:** o movimento da primeira barra é ausente; o True Range inicial é H−L. Com período14, a primeira saída precisa da barra de índice14. Não supõe um candle anterior fictício.
- **Ultimate/Choppiness:** o True Range inicial é H−L. Denominadores nulos deixam o valor ausente. Choppiness não é artificialmente limitado a 0–100, inclusive em cenários de gaps e janela curta.
- **EOM:** primeiro deslocamento de HL2 é ausente; volume zero mantém a contribuição ausente. A SMA exige janela válida completa para recuperar.
- **KST/Coppock:** ROCs começam somente após existir o fechamento de referência; as suavizações precisam de suas próprias janelas completas. Pesos KST são fixos no registro e os períodos são configuráveis.
- **Mass/True Strength:** EMAs usam a primeira observação. True Strength começa com variação zero e razão ausente; seu sinal inicia no primeiro valor válido. Mass não publica razão quando a dupla EMA é zero. Entradas ausentes não atualizam o sinal exponencial.
- **Trend Strength:** preço constante tem variância zero e correlação ausente. Os valores válidos são limitados à faixa teórica −1 a 1 para eliminar ultrapassagem por arredondamento decimal.

A volatilidade histórica usa log(C/C anterior), variância **populacional** (`ddof=0`) e fator √(365×24h/duração da barra). Em 1h reproduz √(365×24); em 1m usa √(365×24×60). A primeira variação é ausente: período30 exige 31 fechamentos. A duração deve ser uniforme e os candles contíguos. Não usa calendário de pregões, fator252, amostragem irregular ou retornos simples.

## Organização e apresentação

`oscillator_components.py` contém os nós e modelos; `oscillator_registry.py`, registro e apresentação. ROCs, RSIs de séries, regressão/correlação e janelas são reaproveitados internamente. Médias, True Range e Wilder usam as primitivas existentes. `factories.py` concentra o contexto Decimal50 dos construtores novos e dos registros de mercado já publicados, conservando seus cálculos.

KAMA e LSMA ficam no preço. Connors/Ultimate usam 0–100; True Strength usa −100–100; Trend Strength usa −1–1; os demais têm painéis próprios e unidades adequadas. Os dois “Strength” são apresentados com nomes distintos: dupla suavização versus correlação com o tempo. O frontend continua sem uma segunda implementação das fórmulas.

Não foram acrescentados níveis horizontais fixos para estes registros, todos os recursos visuais dos scripts nativos ou painéis completos no PDF. O PDF registra parâmetros/seleções e candles; CSV/JSON continuam disponíveis para as séries completas.

## Validação

A fixture `report_oscillator_reference.json` congela **15 casos independentes**, um por registro, em 300 candles horários contínuos. Origem e SHA-256 dos anexos e dataset ficam registrados. Ausências de valor são comparadas exatamente; referências float usam tolerância relativa 1e-9 e absoluta 1e-8 contra Decimal. Os valores não são produzidos pelos novos nós.

A extração pode ser reproduzida sem importar os cálculos do aplicativo:

```sh
python scripts/export_oscillator_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_oscillator_reference.json
```

Há testes de causalidade por prefixos, isolamento, precisão ambiente, aquecimento, empates, preços constantes, amplitude/volume zero, parâmetros inválidos, regressão linear, anualização por intervalo e HTTP/worker para os 15 registros. Os registros anteriores também continuam cobertos pelos testes e referências existentes.

Regressão: **1.075 testes da API**, **quatro integrações reais** e **220 testes do frontend** aprovados.

Resultados consolidados, reprodução e evidências de navegador estão na [documentação do frontend](../../candlelab-web/docs/).

## Pendências

Demais fichas dos 127, incluindo componentes ainda ausentes de outras famílias; pipeline intrabar completo; fontes externas/multiativos/derivativos; composição de ordens/proteções; políticas financeiras uniformes e sessões trimestrais; visualizações geométricas/deslocadas e painéis completos no PDF; grupo completo de Ratings e revisões versionadas das divergências anteriores. Os seis indicadores que motivaram esta etapa — KAMA, Fisher, Connors, Ulcer, Ultimate e Vortex — agora têm registros próprios implementados.
