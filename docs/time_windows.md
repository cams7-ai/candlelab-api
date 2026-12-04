# Janelas de tempo por sessão

As janelas são persistidas no MongoDB na coleção `session_time_windows`, com índices por `id` (único) e `(session_id, id)`. A inicialização normal da API cria os índices; não é necessária migração dos dados existentes.

- `GET /api/v1/sessions/{session_id}/time-windows`: lista somente os cadastros desta sessão, com a paginação padrão (`limit` e `cursor`).
- `POST /api/v1/sessions/{session_id}/time-windows`: recebe `name` (1–200 caracteres, sem nome vazio), `start_time_ms` e `end_time_ms` (inteiros UTC em milissegundos). Retorna 201 com `id`, `session_id`, `created_at` e os campos cadastrados.
- `DELETE /api/v1/sessions/{session_id}/time-windows/{window_id}`: remove somente uma janela da sessão informada e retorna 204. Retorna 404 para cadastro de outra sessão ou inexistente.

O início deve ser menor ou igual ao fim. Os limites são inclusivos pela abertura dos candles, e o intervalo deve conter ao menos um candle do dataset da sessão. A janela pode conter um único candle. Cadastros não alteram candles, indicadores, processamentos ou seus cálculos.

Ao excluir uma sessão sem processamentos, seus cadastros de janela também são removidos. Criar uma janela durante a exclusão da sessão não deixa um cadastro órfão.

Na interface, as janelas começam ocultas e desativadas. Salvar registra os campos informados; utilizar aplica o intervalo; fechar restaura a visualização anterior. Excluir o cadastro não fecha o intervalo que já está sendo exibido.


Intervalos com os mesmos `start_time_ms` e `end_time_ms` na mesma sessão são rejeitados com HTTP 409 e código `TIME_WINDOW_EXISTS`, mesmo com nomes diferentes. Intervalos sobrepostos com limites diferentes e intervalos iguais em sessões distintas são permitidos. Após excluir um cadastro, o intervalo pode ser salvo novamente se não houver outro cadastro com os mesmos limites.

A API consulta os intervalos existentes e usa uma chave primária MongoDB determinística por sessão/início/fim para novos registros, evitando inserções simultâneas duplicadas. Um índice composto por `(session_id, start_time_ms, end_time_ms)` acelera a consulta. Os cadastros antigos, inclusive duplicados, são preservados e reconhecidos na validação; não é necessária migração destrutiva.
