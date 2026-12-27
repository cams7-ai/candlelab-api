# Candles auxiliares para o gráfico secundário

## Aquisição e uso

Em **Candles → Novos candles**, nas abas **Buscar na Binance** e **Enviar JSON**, marque
**Carregar candles para o gráfico secundário**. A opção começa desativada e os fluxos
anteriores continuam disponíveis. Escolha 1m, 3m, 5m, 15m ou 30m, conforme o catálogo da API:
o intervalo deve ser menor que o principal e dividi-lo exatamente. O ativo é compartilhado.

Na Binance, o principal é carregado primeiro. A cobertura auxiliar é calculada sobre os
candles efetivamente retornados, da primeira abertura até o último fechamento, incluindo
todo o último candle principal. A consulta auxiliar usa a última **abertura** necessária
como `endTime`, respeitando a paginação e os limites já existentes. Estimativas anteriores
ao carregamento são identificadas como preliminares. Fontes auxiliares existentes com
mesmo ativo, intervalo e cobertura suficiente são reutilizadas; o vínculo é revalidado na API.
A deduplicação por conteúdo dos uploads e da aquisição principal permanece ativa.

Por JSON, selecione o arquivo principal e um segundo arquivo auxiliar no formato original
Binance (array de linhas com 12 campos). Os arquivos devem conter candles reais, em ordem,
sem duplicatas ou lacunas e com timestamps UTC alinhados ao intervalo declarado. O arquivo
auxiliar pode cobrir um período maior. O formato Binance não contém o símbolo: o ativo é
uma declaração do formulário, compartilhada pelos dois arquivos. Não é possível inferir
o ativo apenas dos preços; confira a origem dos arquivos antes de importar.

O status distingue o principal disponível, o auxiliar em andamento, o sucesso dos dois e
a falha parcial. Após falha auxiliar, o principal permanece publicado; corrija o arquivo ou
intervalo e use **Tentar novamente somente o auxiliar**. Os campos principais ficam
preservados. Também é possível criar a sessão somente com o principal. Desmarcar a opção
não exclui conjuntos já publicados. **Iniciar novo carregamento** libera os campos principais.

Em **Nova sessão**, escolha explicitamente a **Fonte do gráfico secundário (opcional)**.
O fluxo iniciado logo após uma aquisição dupla preenche essa escolha. Os pares já salvos
na API reaparecem mesmo após recarregar a página. Nenhuma fonte é aplicada automaticamente
a outras sessões que reutilizem o mesmo conjunto principal.

## Sessão e visualização

O gráfico secundário aparece somente quando o processamento selecionado está concluído
(`completed`) e registra fonte e intervalo secundários na política. Ele permanece visível enquanto
esse resultado estiver selecionado, usando `secondary_dataset_id` e `secondary_interval` desse resultado.
Sem processamento, ou com resultado principal, na fila, em andamento ou com falha, o
painel não é exibido. Não há controles para recolher ou expandir o secundário. A seleção `visual_dataset_id` da sessão
prepara o formulário de processamento, mas não abre o gráfico por si só. Falhas na leitura
dos candles permitem nova tentativa e mantêm o principal utilizável.

Quando o processamento utiliza candles secundários, os sinais de Compra/Venda são
exibidos exclusivamente no gráfico secundário, respeitando o controle **Sinais**.
O principal exibe os marcadores circulados de execução de Compra/Venda. Sem secundário
habilitado no processamento, sinais e execuções permanecem no principal.
As linhas verticais tracejadas de execução aparecem nos dois gráficos, com as mesmas
cores e âncoras temporais, respeitando o controle **Execuções**. Eventos fora da cobertura
não recebem âncoras artificiais e os eventos armazenados não são alterados.

Os marcadores e guias usam a escala temporal global do gráfico, inclusive ao recortar
uma janela ou trocar as séries. A posição intrabar é interpolada entre coordenadas de
barras inteiras: a biblioteca 5.2 devolve zero para índices fracionários em
`logicalToCoordinate`. O ajuste é apenas de apresentação; os horários, preços, quantidades
e resultados persistidos são preservados.

O secundário posiciona cada sinal no candle que contém `occurred_at_ms`. A seta identifica
Compra/Venda; o horário original em UTC continua disponível no histórico. A âncora `open_time_ms`, o horário de
ocorrência e todos os demais dados armazenados permanecem intactos. Eventos fora da cobertura
não recebem uma âncora artificial; seus horários continuam disponíveis no histórico.

A navegação compartilha os limites temporais UTC e converte-os para cada resolução,
preservando a precisão fracionária da janela e evitando ciclos de atualização. O recorte de
datas do principal também recorta a cobertura auxiliar até o fechamento do último candle
principal selecionado. Os botões de navegação e zoom ficam somente no principal e
controlam os dois gráficos, com acesso por teclado.

Os eixos reservam a mesma largura nos dois gráficos, incluindo o espaço do eixo esquerdo
quando usado no principal, para alinhar horizontalmente as guias. O zoom e a janela UTC
continuam compartilhados. No processamento secundário, a projeção das execuções mantém
a posição fracionária dentro de cada candle, calculada de `occurred_at_ms`. A apresentação
histórica dos processamentos sem esse relógio conserva sua âncora de barra.

O intervalo é sempre o registrado no processamento concluído. Não há seletor, agregação
visual para outra resolução ou escolha automática de uma alternativa. A fonte carregada
deve ter exatamente esse intervalo; em caso de divergência, a interface informa erro e
não desenha outro intervalo. A legenda informa o intervalo utilizado.

Cadastrar o vínculo ou selecionar a preferência da sessão, por si só, não recalcula sinais,
não muda estratégias, parâmetros, comissões, patrimônio ou resultados e não preenche
`intrabar_dataset_id`. A exibição depende do processamento secundário concluído.
A execução com intrabarras continua sendo uma configuração independente do processamento.

## API e persistência

Prefixo: `/api/v1`.

- `POST /datasets` e `POST /datasets/binance` mantêm seus contratos. O catálogo padrão
  inclui 15m e publica sua duração em `acquisition_limits.interval_ms`. Configurações
  personalizadas de instrumentos continuam determinando os intervalos disponíveis.
- `POST /datasets/{principal_id}/visual-sources` recebe `{"dataset_id":"auxiliar_id"}`,
  valida ativo, intervalos, sequência UTC e cobertura dos dois conjuntos e retorna o
  dataset auxiliar (HTTP 200). É idempotente por par, sem substituir outros pares.
- `GET /datasets/{principal_id}/visual-sources` retorna `{"items":[...]}` com os datasets
  auxiliares publicados e disponíveis para seleção explícita.
- `POST /sessions` aceita o campo opcional `visual_dataset_id`, independente dos pares
  cadastrados. O servidor revalida os conjuntos antes de persistir a sessão. GET da sessão
  e a listagem devolvem esse campo; registros antigos usam `null`.

Exemplo de criação:

```json
{
  "name": "BTC com detalhe visual",
  "dataset_id": "principal_id",
  "visual_dataset_id": "auxiliar_id",
  "initial_cash": "1000",
  "fee_rate": "0.001"
}
```

Intervalo incompatível ou cobertura incompleta devolvem HTTP 422 no envelope existente:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Use o mesmo ativo e intervalo menor de 1m, 5m ou 15m que divida o principal.",
    "details": [{
      "field": "visual_dataset_id",
      "reason": "Use o mesmo ativo e intervalo menor de 1m, 5m ou 15m que divida o principal."
    }]
  }
}
```

Datasets inexistentes retornam 404. Erros de importação permanecem associados ao campo
ou à linha inválida. Não existe transação que desfaça o principal quando o auxiliar falha.
Um auxiliar publicado cujo vínculo seja recusado permanece na biblioteca e pode ser excluído
se não estiver em uso.

A coleção MongoDB `visual_sources` registra pares `main_id`/`auxiliary_id`, com `_id`
determinístico por par e índices para consulta e exclusão. A seleção efetiva é armazenada
em `sessions.visual_dataset_id`; o mesmo principal admite sessões com escolhas diferentes.
A inicialização cria os índices de forma aditiva. Não é necessário reescrever datasets,
sessões antigas ou resultados. Clientes antigos podem continuar omitindo o campo novo.

A exclusão de datasets considera sessões que os usam como principal **ou** visual e retorna
409 `DATASET_IN_USE`. As verificações antes e depois da marcação de exclusão protegem a
criação concorrente de sessões. Quando não há sessões ou outras referências impeditivas,
a exclusão remove também os pares disponíveis que mencionam o dataset. Excluir uma sessão
não apaga datasets nem os pares disponíveis para outras sessões. As regras existentes de
análises e execução com intrabarras continuam aplicadas.

## Verificação reproduzível

API: `pytest tests/test_visual_candles.py tests/test_acquisition_limits.py`, além das suítes
existentes de aquisição, armazenamento, sessões e processamento.

Web: `yarn test` e `yarn build`. Os testes `secondaryAcquisition.test.tsx` e
`visualCandles.test.ts` cobrem os dois arquivos, falha parcial, retry sem repetir o principal,
limites efetivos, grupos completos, precisão decimal, horários dos sinais e sincronização.

Para verificar o navegador, inicie uma instância isolada com `yarn demo` e execute
`scripts/validate-secondary-chart.cjs`, configurando `CANDLELAB_WEB_URL`,
`PLAYWRIGHT_MODULE_PATH` e, se necessário, `CHROME_BIN`. O roteiro usa somente dados
sintéticos, injeta uma fixture de resultado concluído em 1m e verifica ausência do gráfico
antes do resultado, intervalo fixo, reload, teclado e larguras 1440/390; escreve screenshots e `results.json` em `CANDLELAB_VISUAL_OUTPUT`
(padrão `/tmp/candlelab-secondary-visual`). O roteiro exige o banner de demonstração.
Não substitui um teste de conectividade com a Binance ou de integração com MongoDB real.


## Sinais secundários com execução principal

O contrato anterior `SECONDARY_SIGNALS@2` usa `PRIMARY_NEXT_OPEN@1`:
os sinais são avaliados no fechamento de cada candle secundário e as ordens executam
somente na próxima abertura do principal. Por exemplo, um sinal de 5m confirmado às
19:14:59.999 UTC agenda a compra para 20:00 UTC quando o principal é de 1h. O preço
base é a abertura principal, com os custos configurados. Os períodos da estratégia
contam candles secundários; o contexto usa somente candles principais já fechados.

Há uma única intenção pendente. O primeiro sinal aceito fica vinculado à ordem;
sinais repetidos recebem `PENDING_PRIMARY_ORDER` e não duplicam compras/vendas.
Um sinal contrário cancela a intenção com `SIGNAL_CANCELLED_BY_OPPOSITE`.
Saídas de risco têm prioridade e não são canceladas por novas entradas. A ordem
é: bloqueio por perda diária, stop de proteção, alvo e liquidação final.
Uma saída de maior prioridade substitui a pendente; a anterior recebe
`RISK_EXIT_REPLACED` vinculado ao sinal original, e um novo sinal identifica
qual saída será executada. Repetições e riscos de menor prioridade não substituem
a ordem já pendente. Stops,
alvos e risco diário são avaliados em candles secundários fechados, mas também
aguardam a próxima abertura principal, sem preenchimento em extremos intrabar.
Ordens stop/limit só executam se o gatilho/limite for atendido nessa abertura;
caso contrário expiram. Não há execução fabricada quando falta uma abertura
principal posterior (`NO_FUTURE_PRIMARY_OPEN`).

Quando a liquidação final é solicitada, ela ocorre na última abertura principal
da amostra: a intenção é registrada no fechamento secundário anterior à abertura,
e não se aceitam novas entradas a partir dessa janela. Sem liquidação, a posição
final é mantida e marcada a mercado. Essa regra também vale no perfil comum e
nos recortes trimestrais.

Resultados históricos `SECONDARY_SIGNALS@1` / `SECONDARY_NEXT_OPEN@1` preservam a
execução na abertura secundária e continuam reproduzíveis. O worker escolhe o motor
pela versão salva; nenhuma migração ou reescrita de resultados é necessária. A
comparação de configurações não reutiliza resultados @1 como equivalentes aos novos
processamentos @2. Interface e PDF distinguem os intervalos de sinais e execuções.


## Comparação controlada e aquecimento alinhado (`SECONDARY_SIGNALS@3`)

Novos processamentos usam `SECONDARY_SIGNALS@3`. O contrato mantém sinais no
secundário e execuções na próxima abertura principal. Por padrão, o aquecimento
explícito usa a duração do principal: `warmup_bars=240`, principal de 1h e fonte de
5m correspondem a 2.880 candles secundários. Em 1m, correspondem a 14.400. A
conversão é interna, após validar o número informado; o snapshot conserva o valor
original de 240. Os demais períodos dos indicadores continuam no secundário.

O checkbox **Alinhar aquecimento ao período principal** controla `warmup_basis`
(`primary`, padrão; ou `secondary`). Os filtros `trend_filter`,
`confirmation_filter`, `body_filter` e `cooldown_filter` são booleanos estritos e
podem ser desativados individualmente. Todos continuam habilitados por padrão;
não se escolhe uma configuração automaticamente pelo lucro de um histórico.
Desativar um filtro não desativa os controles de posição, custos ou risco.

A política preserva `secondary_warmup_basis`, `secondary_effective_warmup_bars`,
a configuração JSON completa e o contrato @3. Formulário, parâmetros efetivos e
PDF exibem essas escolhas. Configurações com outro aquecimento ou conjunto de
filtros não são reutilizadas como processamentos equivalentes.

Contratos @1 e @2 mantêm o aquecimento em candles secundários e todos os filtros
originais ativos ao serem reproduzidos. @1 executa no secundário; @2 mantém a
execução principal. Não há migração nem reescrita dos resultados salvos.

### Comparação local reproduzível

No repositório da API, o comando abaixo lê snapshots locais e produz somente
`comparison.json` e `comparison.md`, sem acessar o banco ou enfileirar resultados:

```bash
.venv/bin/python -m candlelab.compare_secondary \
  --primary-run referencia-principal.json \
  --secondary-run referencia-secundaria.json \
  --primary-candles candles-principais.json \
  --secondary-candles candles-secundarios.json \
  --output /tmp/candlelab-secondary-controlled
```

Cada referência deve conter `run` (resposta de `GET /runs/{id}`) e `session`
(resposta de `GET /sessions/{id}`). Os arquivos de candles contêm o array completo
de `items` de `GET /datasets/{id}/candles`, reunindo todas as páginas. O plano é
restrito a `TV_BAR_UP_DOWN@1`, custos nativos iguais, `keep_open` e aquecimento
explícito. O recorte temporal exige até 10.000 candles principais de aquecimento.

O plano fixo compara principal, contrato secundário @2, secundário alinhado,
remoção de cada filtro isoladamente e remoção dos quatro filtros. Separa 70% dos
candles posteriores ao aquecimento e verifica os 30% finais em carteiras novas,
com história anterior apenas para aquecimento e contexto. As configurações não
são ordenadas nem aplicadas pelo maior lucro. Dados já examinados constituem uma
verificação retrospectiva, não uma validação independente fora da amostra.

Na comparação de 23/12/2026 havia apenas 45 candles principais após o aquecimento
(31 no primeiro recorte e 14 no final). Aquecimento alinhado e somente o filtro de
tendência desativado produziram +119,61 USDT no período completo e +23,04 USDT no
recorte final, incluindo custos. A confirmação de alta permaneceu ativa. A amostra
pequena e já examinada não comprova rentabilidade em novos dados; o padrão não foi
alterado para adotar essa combinação.


O alinhamento aplica-se ao aquecimento global (`warmup_bars` dos parâmetros da
estratégia). Se a seleção não expõe esse aquecimento, o controle fica inativo;
aquecimentos dos componentes e períodos dos indicadores continuam no secundário.
