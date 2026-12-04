# Referências geométricas causais, gaps e Chop Zone — 0.4.0

Atualização posterior: [o PDF de análises agora inclui painéis de indicadores](../../candlelab-web/docs/). As limitações de PDF descritas abaixo registram o estado desta etapa.

Atualizado em 25/11/2026. Implementados **seis registros**, elevando o catálogo de **112 para 118 cálculos**. Permanecem **62 estratégias/componentes** e executores específicos para as **23 fichas de estratégias**. Registros e versões não equivalem a fichas distintas dos 127; o catálogo permanece incompleto.

Os registros estão integrados à análise independente, schemas, seleção de saídas, snapshots, worker, persistência, gráficos e CSV/JSON. Não alteram as regras de trading anteriores. Versão mantida em 0.4.0, sem dependências novas. As 112 entradas anteriores do catálogo foram comparadas integralmente e permanecem idênticas.

## Correspondência, fórmulas e limites

| Ficha | Registro | Defaults e fórmula | Equivalência |
| --- | --- | --- | --- |
| 011 — Auto Fib Extension | `PIVOT_FIB_EXTENSION@1` | Pivôs3/3, últimas três âncoras alternantes A/B/C; `C+r×(B−A)` para r=1/1,272/1,618. | Adaptação online das fórmulas do anexo; sem filtros proprietários Auto Fib ou objetos interativos. |
| 012 — Auto Fib Retracement | `PIVOT_FIB_RETRACEMENT@1` | Mesma seleção de três âncoras; `C−r×(C−B)` para r=0,382/0,5/0,618. | Adaptação online; exige a terceira âncora, sem antecipar níveis com apenas dois pivôs. |
| 014 — Auto Pitchfork | `PIVOT_PITCHFORK@1` | Mediana A→ponto médio de B/C; paralelas por B e C; valor projetado no candle atual. | Fórmula de Andrews com seleção independente; sem filtros Auto Pitchfork ou desenho retrospectivo completo. |
| 015 — Auto Trendlines | `PIVOT_TRENDLINE@1` | Últimos dois fundos3/3 confirmados; projeção linear. `side=high` permite os dois últimos topos. | Método independente do anexo; sem seleção nativa de candidatos, suportes/resistências ou objetos interativos. |
| 029 — Chop Zone | `CHOP_ZONE@1` | `(EMA34 atual−EMA34 anterior)/ATR14`; zona positiva>0,1, negativa<−0,1, neutra entre limites. | Adaptação normalizada do anexo; não é réplica do algoritmo de ângulo/cores nativo. |
| 046 — Gaps | `RANGE_GAPS@1` | L atual>H anterior ou H atual<L anterior, entre candles contíguos. | Detecção numérica de nova lacuna; sem caixas persistentes, cobertura/fechamento ou histórico de gaps ativos. |

Essas correspondências não significam paridade com todas as opções do TradingView. Os quatro anexos geométricos selecionam âncoras finais retrospectivamente e desenham suas projeções depois da confirmação. A implementação mantém uma seleção **online** em cada fechamento e preserva os pontos que já publicou. Por isso, a série histórica inteira difere da figura do anexo com âncoras finais fixas; o ponto final com as mesmas âncoras foi comparado numericamente.

## Seleção e disponibilidade das âncoras

O kernel compartilhado de pivôs exige `left` barras à esquerda e `right` barras fechadas à direita, ambos3 por padrão. Empates de máximas/mínimas são aceitos. O ponto central só é conhecido depois da confirmação; valores nunca são colocados retroativamente no candle central.

Para Fibonacci e Pitchfork, são mantidas até três âncoras alternantes. Um pivô do lado oposto é acrescentado; um pivô consecutivo do mesmo lado substitui o último apenas se for mais extremo. Empate de preço não substitui a âncora. Se topo e fundo forem confirmados no mesmo candle, topo é processado primeiro e fundo depois, conforme a ordenação dos eventos do anexo. Não se aplica um filtro adicional de distância ou ATR que não esteja descrito nessa adaptação.

As duas variantes Fibonacci e o Pitchfork só publicam quando existem três âncoras. Extensão usa a amplitude assinada B−A; retração usa C−B, preservando movimentos ascendentes/descendentes sem clamps. Os níveis ficam constantes até mudar a seleção de âncoras. As saídas de origem identificam os tempos centrais selecionados.

Pitchfork calcula a inclinação entre A e o ponto médio de B/C em coordenadas de **índice de candle**, não de milissegundos. Aplica essa inclinação a A/B/C e avalia as três retas no candle atual. Um denominador geométrico nulo mantém as saídas ausentes. As projeções avançam até mudar a seleção; não estendem desenhos sobre candles anteriores à confirmação.

A reta de tendência usa os dois últimos pivôs brutos confirmados do lado selecionado, mesmo com preços iguais. Não utiliza o filtro alternante dos Fibs. O default corresponde aos fundos do anexo 015; topos são uma extensão local explícita. Antes do segundo pivô, a saída é ausente. Após confirmar o segundo, publica a extrapolação corrente; os timestamps das duas origens permanecem disponíveis para auditoria.

Novas confirmações podem mudar a seleção atual, mas não reescrevem os pontos anteriormente persistidos. Cálculos sobre prefixos foram comparados aos mesmos prefixos de execuções mais longas. O estado mantém filas limitadas para as âncoras e reutiliza a janela de pivôs existente.

## Chop Zone e gaps

Chop Zone reutiliza EMA com semente no primeiro fechamento e ATR Wilder com o primeiro TR=H−L. O primeiro valor exige EMA anterior e ATR válido. ATR zero produz ausência, sem forçar inclinação neutra. `zone` vale +1 acima do limiar,−1 abaixo do negativo e0 nos demais valores válidos; tocar exatamente o limite é neutro. O limiar é uma string decimal em [0,100], respeitando 24 dígitos/12 casas; períodos são inteiros estritos positivos.

Gaps reutiliza o relógio uniforme para não confundir falta de dados com uma lacuna de preços. Na primeira barra, todas as saídas são ausentes. Em barras seguintes sem gap novo, `direction=0` e limites ausentes. Num gap de alta, `lower=H anterior`, `upper=L atual`, `direction=+1`; num gap de baixa, `lower=H atual`, `upper=L anterior`, `direction=−1`. Igualdade nas bordas não cria gap de amplitude zero.

A ausência de limites na barra seguinte significa que não houve **nova detecção**; não informa que gaps antigos foram preenchidos. Rastreamento de cobertura, caixas e lista de gaps ativos permanecem pendentes. O anexo tem um gap real no índice 2993, fora do prefixo de teste de 1.200 barras; ele é validado separadamente com suas duas barras originais, além dos exemplos manuais de alta/baixa.

## Arquitetura e apresentação

`geometry_components.py` concentra modelos, estado de âncoras e cálculos. `geometry_registry.py` concentra registro e apresentação. Pivôs, EMA, ATR, relógio UTC e contexto Decimal50 são reutilizados. O frontend continua consumindo cálculos e schemas da API, sem uma segunda implementação das fórmulas. O catálogo demonstrativo é regenerado da API.

Níveis Fibonacci, projeções Pitchfork/reta e limites de gaps ficam no preço. Inclinação normalizada tem painel de razão; zona/direção têm histogramas−1…1 separados. Tempos A/B/C e origens da reta são preservados na API/exports e omitidos das linhas numéricas por sua unidade `timestamp_ms`.

São séries de valores conhecidos em cada fechamento, não objetos geométricos interativos ou desenhos nativos completos. O PDF mantém seleção, parâmetros e candles; painéis completos dos indicadores não foram acrescentados. Não há novas ordens, sinais de trading, ledger, patrimônio ou resumo financeiro.

## Validação e reprodução

`tests/fixtures/report_geometry_reference.json` contém seis casos independentes em 1.200 candles horários. Chop Zone vem da série do anexo 029; gaps vêm dos eventos 046. Para as projeções online, a extração consome os eventos de pivôs confirmados do anexo 077 e calcula as fórmulas independentemente em float, sem importar kernels da aplicação. `reference_type` distingue essa reconstrução de uma comparação direta à série do anexo.

Há também uma janela final de 300 candles, suficiente para reconstruir as âncoras finais dos anexos 011/012/014/015, e os respectivos pontos finais/timestamps congelados. Todos os quatro foram comparados ao desenho retrospectivo original no mesmo ponto final. O gap real posterior ao prefixo tem seu próprio recorte de duas barras. Hashes SHA-256 do dataset, dos eventos de pivô e dos anexos são preservados.

```sh
python scripts/export_geometry_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_geometry_reference.json
```

A extração foi repetida e conferida byte a byte. Ausências são comparadas exatamente; referências float usam tolerâncias relativa 1e-9/absoluta 1e-8 contra Decimal. Há cálculos manuais para Fibonacci, Pitchfork e reta, empates, substituição de extremos, topos/fundos, confirmação, limites estritos, ATR zero, gaps de preço/dados, causalidade, isolamento, precisão ambiente, parâmetros e metadados. Testes HTTP/worker cobrem os seis registros.

**1.431 testes da API**, **oito integrações reais** e **228 testes do frontend** aprovados. Dois testes HTTP antigos opt-in continuam ignorados na suíte comum. Ruff, TypeScript, Prettier e builds normal/demo aprovados.

A oitava integração real persiste e reabre os seis registros em 1.200 candles, comparando valores/origens com as referências online e sem séries financeiras. Formulários também foram verificados com confirmação personalizada, seleção de saídas e reta por topos.

Chrome 158 verificou 1.200 pontos, saídas restritas, referências online/origens, atraso de confirmação, recarga, zoom e desktop/celular. CSV/JSON percorreram seis páginas reais por formato; PDF de parâmetros também baixado. Capturas finais foram inspecionadas e os processos próprios/banco temporário removidos.

[Interface, reprodução e evidências](../../candlelab-web/docs/).

## Pendências

Filtros e desenhos nativos completos de Auto Fib/Pitchfork/Trendlines; preenchimento/rastreamento de gaps; algoritmo/cores nativos de Chop Zone; demais fichas dos 127 e equivalências parciais; vínculo intrabar entre datasets/execução; fontes externas/multiativos/derivativos; composição de ordens/proteções; políticas financeiras uniformes e sessões trimestrais; painéis completos no PDF; Ratings completo e revisões versionadas anteriores.
