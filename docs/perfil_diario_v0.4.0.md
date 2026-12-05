# Perfil do dia UTC anterior por minutos — 0.4.0

Atualizado em 05/12/2026.

## Correspondência e escopo

A ficha **013 — Auto Key Levels - BETA** ganha o registro `PRIOR_DAY_VOLUME_PROFILE@1`, explicitamente identificado como **aproximação HLC3 por candles reais de 1 minuto**. O catálogo passa de 119 para **120 registros de cálculo**; permanecem 62 estratégias/componentes e executores para as 23 fichas de estratégias. Isso não corresponde a 120 fichas distintas nem encerra a cobertura dos 127 indicadores.

A análise independente recebe o indicador com schema, seleção de saídas, snapshots, worker, persistência, gráfico e CSV/JSON completos. O cálculo exige candles reais de 1m. A sessão pode usar outro intervalo intradiário ou diário, desde que seja vinculada uma fonte auxiliar de 1m do mesmo ativo e cada candle principal esteja contido em um único dia UTC. Sem vínculo, permanece a exigência de sessão de 1m. O catálogo publica `required_interval` para a validação da interface. Os dados taker/agressores e candles de 5m/1h não são convertidos silenciosamente em minutos.

## Fórmula e disponibilidade

Parâmetros: `bins`, inteiro entre 2 e 200 (padrão 24); `value_area_fraction`, string decimal em (0,1] (padrão `"0.7"`). O volume-base inteiro de cada minuto é alocado à faixa que contém HLC3. As faixas têm largura uniforme entre mínima e máxima do dia completo. A conta usa H+L+C antes da divisão para evitar arredondar precocemente HLC3 nas bordas; o preço máximo pertence à última faixa.

POC é o centro da faixa de maior volume; em empate, usa a faixa de menor preço. A área começa no POC e cresce pela faixa vizinha de maior volume até atingir a fração solicitada. Em empate entre vizinhas, expande primeiro para a esquerda. VAL é a borda inferior da primeira faixa incluída; VAH, a borda superior da última. A área é contígua e pode exceder a fração alvo, pois inclui faixas inteiras.

| Saída | Significado | Apresentação |
|---|---|---|
| `poc` | Centro da faixa de maior volume | Preço |
| `val` / `vah` | Bordas da área de valor | Preço |
| `previous_high` / `previous_low` | Extremos dos minutos do dia anterior | Preço |
| `profile_day_time_ms` | Meia-noite UTC do dia usado no perfil | Timestamp, fora das linhas de preço |

O dia precisa conter os **1.440 minutos completos**, começando à meia-noite e terminando às 23:59:59.999 UTC. A publicação ocorre no fechamento do primeiro minuto do dia seguinte, seguindo a disponibilidade de fechamento do pipeline. Não há valores retroativos durante o dia que formou o perfil. Os níveis ficam constantes durante o novo dia; o seu próprio OHLC/volume não altera os níveis anteriores.

O primeiro dia parcial não gera perfil. A validação compartilhada de relógio rejeita gaps, duplicatas, ordem incorreta e candles não uniformes. Com volume total zero, POC/VAL/VAH são nulos, mas extremos e origem continuam conhecidos; não é escolhido um POC arbitrário. Com amplitude zero e volume positivo, os três níveis coincidem com o preço único. Esses casos degenerados têm convenções explícitas, sem alegar que foram comparados a situações equivalentes do anexo.

## Arquitetura e limites

`profile_components.py` separa o kernel de distribuição/expansão da gestão do dia anterior. `profile_registry.py` concentra schema, registro e apresentação. São reutilizados `UTCSession`, `UniformClock`, as constantes de dia/minuto, factory/grafo Decimal50, metadados e todo o pipeline da análise. O cálculo mantém no máximo 1.440 tuplas de preço/volume e até 200 faixas por dia. O leitor de fonte auxiliar conserva também os seis níveis de cada dia completo da fonte para alinhamento ao principal. Não há dependência nova, migração, mudança de versão ou alteração das regras de trading.

As **119 entradas anteriores do catálogo** foram comparadas integralmente e permanecem idênticas. O catálogo demo foi regenerado pelo exportador existente; o demo continua ilustrativo, sem novo motor de cálculo no navegador.

O anexo 013 já declara ser uma aproximação. Não se reproduzem o built-in proprietário, seleção automática de zonas, distribuição dos negócios por preço, perfil visível/por sessão arbitrária, histograma horizontal de volumes ou execução de ordens por esses níveis. O gráfico exibe as linhas numéricas disponíveis e o timestamp é exportado; a apresentação nativa completa permanece parcial. O vínculo de fonte auxiliar permite reproduzir o cálculo em 1m com apresentação no gráfico de 1h do relatório.

## Validação

**1.468 testes da API**, **dez integrações reais** MongoDB/Redis e **247 testes do frontend** aprovados. Dois testes HTTP opt-in do frontend continuam ignorados. Ruff, TypeScript, Prettier e builds conectado/demo aprovados.

- Referência independente: **1.560 minutos reais**, dia 23/11/2026 e primeiras duas horas de 24/11/2026, com POC/VAL/VAH/extremos do anexo 013. Fontes, histograma e índices da área preservados; hashes e reextração byte a byte conferidos. Valores confrontados com tolerância absoluta 1e−8/relativa 1e−9.
- Testes manuais de bins, máximo na última faixa, empates do POC e da expansão, área de 100%, preço único, volume zero, dia parcial e recuperação, rejeição de intervalo/gap, precisão ambiente, causalidade e parâmetros inválidos. Canonicalização decimal dos parâmetros independe da precisão ambiente.
- HTTP/worker: rejeição antes da fila em dataset incompatível, restrição de saídas, snapshot de dataset/metadados e conclusão sem resumo financeiro. MongoDB real reabre todos os pontos e confere os seis campos, sem eventos, patrimônio ou ledger.
- Chrome 158, API/worker reais: perfil padrão e SMA2 de controle configurados pela interface; 1.560 pontos e sete colunas; níveis do anexo, ausência de publicação nos primeiros 1.440 minutos, estabilidade durante o novo dia, SMA independente, recarga, zoom e desktop/celular. CSV/JSON completos percorreram **oito páginas reais de indicadores** (quatro por formato, limite 500). Capturas inspecionadas; processos próprios e banco exclusivo do ensaio removidos, sem limpar Redis ou bancos usuais.

## Reprodução

Fixture: `tests/fixtures/report_profile_reference.json.gz` na API. Extração: `python scripts/export_profile_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_profile_reference.json.gz`. Fonte documental: ficha 013 do relatório e seus anexos, no projeto `candlelab-docs`.

## Fonte auxiliar de 1m em sessão de 1h — exemplo 013

Importe os candles reais de 1m em Aquisição de dados. Em Novo processamento → Análise de indicadores, adicione o perfil diário e selecione a fonte auxiliar do mesmo ativo. O seletor lista datasets cuja extensão temporal cobre os dias UTC anteriores; o servidor verifica a continuidade de cada dia necessário antes de enfileirar. É possível atualizar a lista após importar a fonte em outra aba.

Para uma sessão iniciada em 24/11/2026, a fonte deve começar, no mínimo, em 23/11/2026 às 00:00 UTC. Para cada dia UTC presente na sessão, são necessários os 1.440 minutos do dia imediatamente anterior. A fonte pode terminar às 23:59 do dia anterior ao último dia da sessão. Não é necessário fornecer minutos futuros para publicar o perfil anterior. Os candles do principal não podem atravessar a meia-noite UTC.

Exemplo de requisição (substitua o ID do dataset):

```json
{
  "indicators": [{
    "key": "perfil",
    "indicator_id": "PRIOR_DAY_VOLUME_PROFILE@1",
    "parameters": {"bins": 24, "value_area_fraction": "0.7"}
  }],
  "dataset_sources": {"perfil": {"BTCUSDT": "ID_DATASET_1M"}}
}
```

O worker usa o mesmo kernel HLC3/volume-base e precisão Decimal50, selecionando exclusivamente os níveis do dia UTC anterior ao candle principal. Os resultados são associados ao timestamp de abertura do candle principal e disponibilizados pelo pipeline no fechamento. `profile_day_time_ms` identifica o dia de origem. Os parâmetros efetivos mostram a fonte de cálculo; `policy.analysis_sources` registra ID, ativo, intervalo e hash, que participam da chave de cache. A execução verifica o snapshot e a exclusão de datasets vinculados fica bloqueada.

Validação adicional: `tests/test_profile_sources.py` cobre equivalência com o grafo de 1m e o anexo independente, estabilidade intradiária, ausência de dependência do dia corrente, cobertura incompleta, ativo/intervalo incompatível, API/worker e retenção da fonte. Os testes do frontend cobrem seleção, cobertura temporal e bloqueio sem vínculo. O fluxo original de sessões de 1m permanece disponível.


## Processar uma janela salva

Ao adicionar `PRIOR_DAY_VOLUME_PROFILE@1` à análise, o campo **Período do processamento** permite selecionar uma janela previamente cadastrada na sessão. Sem seleção ou sem janelas cadastradas, permanece **Todo o histórico da sessão (padrão)**.

O recorte inclui candles cuja abertura pertence ao intervalo salvo, com os dois extremos inclusivos, e se aplica a todos os indicadores da análise. O aquecimento dos demais indicadores começa no recorte. A cobertura auxiliar de 1m e as datas preenchidas no modal acompanham o período escolhido: uma janela inteiramente em 24/11/2026 exige os 1.440 candles de 23/11/2026, mesmo quando a sessão original contém vários meses. Ao trocar o período, selecione novamente as fontes.

A requisição aceita `time_window_id` opcional. A API valida que a janela pertence à sessão e contém candles, confere a cobertura de 1m e congela nome, limites efetivos e quantidade de candles em `policy.analysis_time_window`. O worker processa esse snapshot, inclusive se a janela original for excluída após o envio. Os parâmetros efetivos exibem o período processado. Em sessões de 1m com janela selecionada, também é necessário escolher uma fonte cobrindo os dias anteriores completos; pode ser o próprio dataset principal se tiver essa cobertura.
