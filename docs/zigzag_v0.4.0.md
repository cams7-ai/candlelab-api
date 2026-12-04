# Zigzag — estados publicados na confirmação — 0.4.0

Atualizado em 25/11/2026.

## Correspondência e escopo

A ficha **126 — Zigzag** passa a ter o registro `ZIGZAG_CONFIRMED@1`. É uma **implementação parcial/online** das regras numéricas do anexo, sem reproduzir o desenho retrospectivo nativo. O catálogo passa de 122 para **123 registros de cálculo**, mantendo 62 estratégias/componentes e executores para as 23 fichas de estratégias. As 122 entradas anteriores foram comparadas integralmente e permanecem idênticas. Versão mantida em 0.4.0; sem dependência nova, migração ou alteração das regras de trading.

Por ficha, são **117 indicadores com alguma cobertura (incluindo parcial)** e **dez sem implementação específica**. Esta classificação não significa 117 indicadores completos/equivalentes ao TradingView. O Zigzag continua com pendência visual explícita.

## Seleção dos pivôs

Parâmetros: `left` e `right` inteiros de 1 a 10.000 (padrão 3/3); `minimum_reversal_pct` string decimal entre 0 e 100 (padrão `"2"`). O kernel de pivôs existente é reutilizado: extremos iguais são aceitos e só são conhecidos ao fechar todas as barras da direita.

O primeiro pivô confirmado é aceito sem exigir reversão prévia. Um candidato do mesmo lado substitui o extremo vigente somente se for estritamente mais forte (topo maior ou fundo menor). Igual ou mais fraco é ignorado. Um candidato do lado oposto é aceito se a variação absoluta desde o extremo vigente atingir o percentual mínimo, com limite inclusivo. A comparação evita divisão: `abs(novo−vigente)×100 >= percentual×vigente`.

Quando topo e fundo confirmam no mesmo candle, processa primeiro o topo e depois o fundo, como a ordenação do anexo. Ambos os eventos aceitos são preservados, mesmo que o estado final daquele ponto seja o fundo. Com desvio zero, mudanças de lado sem diferença de preço são permitidas; com preço constante e desvio positivo, o primeiro topo permanece vigente. Não se inventa uma trajetória intrabar ou regra financeira para desempatar.

## Séries e disponibilidade

| Saída | Conteúdo | Unidade/painel |
|---|---|---|
| `value` | Preço do extremo vigente aceito; pode ser substituído em observações futuras | Preço |
| `previous` | Preço do extremo anterior de lado oposto, quando existe | Preço |
| `high` / `low` | Eventos de topo/fundo aceitos apenas naquele candle de confirmação, incluindo substituições mais fortes | Preço |
| `side` | +1 para topo vigente; −1 para fundo vigente | Estado separado, sem ordens |
| `pivot_time_ms` | Abertura do candle onde ocorreu o extremo vigente | Timestamp, fora das escalas de preço |
| `previous_time_ms` | Origem do extremo anterior | Timestamp, fora das escalas de preço |

Antes do primeiro pivô aceito, todos os campos são nulos. Depois, estado e origens são mantidos; `high`/`low` continuam nulos em candles sem evento aceito. O primeiro valor possível no padrão 3/3 é no índice 6, se o candle central atender aos critérios. A origem fica três barras atrás da publicação, sem reposicionar o ponto persistido no passado. Origens podem coincidir quando dois extremos são aceitos no mesmo candle.

Os pontos anteriores não são reescritos quando surge um extremo mais forte. Isso não transforma o último extremo em pivô final do desenho: ele é o estado conhecido naquele instante. A versão diferencia confirmação do pivô local e estabilização da última perna do Zigzag.

## Arquitetura e interface

`zigzag_components.py` concentra parâmetros e estado de seleção. Reutiliza `Pivots`, `PivotParameters`, `Anchor`, `AnchorParameters`, entrada decimal e factory/grafo Decimal50. Mantém os dois últimos extremos e a janela limitada do kernel, sem guardar toda a sequência. Registro e apresentação ficam na família geométrica, separados das regras de trading.

O pipeline de análise independente, schema, seleção de saídas, snapshots, worker, persistência, paginação, gráfico e CSV/JSON é compartilhado. A interface configura as janelas e o desvio e saídas sem cálculo de seleção no navegador. O catálogo demo foi regenerado pelo exportador existente; continua ilustrativo.

O gráfico apresenta as séries genéricas no tempo de confirmação, com o lado em painel próprio. **Não desenha a polilinha retrospectiva do anexo nos tempos originais dos extremos**, nem a última perna provisória nativa, marcadores especializados ou ferramentas editáveis. Linhas genéricas de eventos não equivalem à geometria final do Zigzag. Para uma visualização menos carregada, selecione somente o estado vigente/lado/origem, ou as saídas de eventos desejadas. Os exports preservam todas as observações e campos selecionados.

## Validação

**1.506 testes da API**, **doze integrações reais** MongoDB/Redis e **254 testes do frontend** aprovados. Dois testes HTTP opt-in do frontend continuam ignorados. Ruff, TypeScript, Prettier e builds conectado/demo aprovados.

A fixture `report_zigzag_reference.json.gz` contém 1.200 candles horários reais e sete séries reconstruídas independentemente dos eventos do anexo 077, com seleção por frações exatas e limiar 2%. Preserva **97 eventos aceitos** e **45 âncoras** no fim do recorte. As 44 anteriores à última foram conferidas com o desenho final do anexo 126; a última pode ser substituída depois do recorte. Hashes dos três arquivos de origem foram preservados; reextração repetida byte a byte. O exportador não importa cálculos da aplicação.

Testes manuais cobrem aquecimento/atraso, substituição estrita, empate, desvio abaixo/igual/acima de 2%, preço constante, desvio zero, eventos simultâneos, origem do extremo anterior, precisão ambiente, causalidade, isolamento, parâmetros inválidos e metadados/saídas restritas. HTTP/worker preserva snapshot e conclui sem séries financeiras. A integração real reabre os 1.200 pontos e confere os sete campos, sem eventos de trading, patrimônio ou ledger.

Chrome 158, API/worker reais: Zigzag padrão e SMA2 de controle; recarga, zoom, desktop/celular e CSV/JSON completos. Os sete campos foram comparados em todos os pontos com a referência independente; SMA2 final foi calculada separadamente. Exportações percorreram **12 páginas reais de indicadores**, seis por formato (limite 200). Capturas finais inspecionadas; processos próprios e banco exclusivo do ensaio removidos, sem limpar Redis ou bancos usuais.

## Reprodução e pendências

Fixture: `python scripts/export_zigzag_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_zigzag_reference.json.gz` na API. Fontes: OHLC horário e anexos 077/126 do pacote documental local.

Continuam sem implementação específica: **003, 004, 021, 033, 035, 063, 066, 074, 083 e 117**. Além do desenho retrospectivo do Zigzag, permanecem outras equivalências parciais, fontes externas/multiativos/derivativos, desenhos especializados, vínculo intrabar entre datasets/execução, composição de ordens/proteções, políticas financeiras uniformes, sessões trimestrais, ampliação de Ratings e apresentações sazonais adicionais.
