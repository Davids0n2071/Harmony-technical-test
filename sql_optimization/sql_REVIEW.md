
Review · MD
# Review — SQL Optimization
 
Auditoría de las 5 queries en `queries.py`, con la solución implementada en
`queries_v2.py`.
 
## Query 1 — Active users and their order count
 
- **Problema:** patrón N+1. Una query trae los usuarios activos, y luego
  se ejecuta **una query adicional por usuario** para contar sus órdenes.
  Con 10,000 usuarios activos, esto son 10,001 queries en vez de 1.
  También usaba `SELECT *`, trayendo columnas que no necesariamente se
  usan después.
- **Fix:** una sola query con `LEFT JOIN` + `GROUP BY` + `COUNT(o.id)`.
  Se usa `LEFT JOIN` (no `INNER JOIN`) para no excluir usuarios activos
  que aún no tienen ninguna orden — deben aparecer con `order_count = 0`,
  igual que en el comportamiento original.
- **Por qué mejora:** pasa de O(n) queries a 1 sola query. El motor de
  base de datos puede optimizar el join y el conteo de forma set-based,
  en vez de que la aplicación orqueste miles de round-trips a la base de
  datos uno por uno.
## Query 2 — Top-selling products
 
- **Problema:** mismo patrón N+1, pero escondido dentro de una sola
  sentencia SQL: la subquery `(SELECT SUM(...) ...)` es una **subquery
  correlacionada**, que se vuelve a ejecutar por cada fila de `products`.
  Además, el `SELECT DISTINCT` no cumplía ningún propósito real una vez
  agregado el `GROUP BY` correcto — solo agregaba costo de duplicación
  innecesario.
- **Fix:** se reemplaza la subquery correlacionada por `LEFT JOIN`s hacia
  `order_items` y `orders` (filtrando `status = 'paid'` directamente en
  la condición del join), agregando con `GROUP BY` + `SUM`.
- **Por qué mejora:** la agregación se calcula una sola vez, de forma
  set-based, en vez de recalcularse fila por fila.
## Query 3 — Users who purchased from a specific category
 
- **Problema:** 4 niveles de subqueries anidadas con `IN (SELECT ...)`,
  que la mayoría de motores de bases de datos ejecutan de forma menos
  eficiente que un JOIN equivalente (materializan cada subconjunto
  intermedio). Más grave aún: `category_name` se interpolaba directo en
  el string SQL con f-string — **vulnerabilidad de SQL injection**. Por
  ejemplo, un valor como `category_name = "x' OR '1'='1"` alteraría la
  query completa.
- **Fix:** se reescribe como una cadena de `INNER JOIN`s (semánticamente
  equivalente), y se usa una query parametrizada (`%s` + tupla de
  parámetros) en vez de interpolación de string.
- **Por qué mejora:** el JOIN le da al optimizador de queries más
  flexibilidad para elegir el orden de ejecución y usar índices; la
  parametrización elimina por completo el riesgo de inyección SQL.
## Query 4 — Product keyword search
 
- **Problema:** `SELECT *` (trae columnas innecesarias), sintaxis de
  join antigua por coma (`FROM products p, categories c`) — riesgosa
  porque si alguna vez se olvida la condición del `WHERE` que actúa como
  join, se convierte accidentalmente en un producto cartesiano completo.
  También interpolación por f-string de `keyword` (SQL injection), y uso
  de `LIKE '%keyword%'` con comodín al inicio, que impide que un índice
  B-tree estándar se use (obliga a escanear todas las filas).
- **Fix:** sintaxis explícita de `INNER JOIN`, columnas explícitas en el
  `SELECT`, y query parametrizada. Se mantiene `LIKE '%keyword%'` porque
  el ejercicio no requiere infraestructura de full-text search, pero se
  documenta la alternativa real de producción abajo, en la sección de
  índices.
- **Por qué mejora:** elimina el riesgo de inyección y el riesgo de
  cross-join accidental; el `LIKE` con comodín al inicio sigue siendo el
  cuello de botella real, que requiere un índice full-text para
  resolverse de fondo (no solo reescribir la query).
## Query 5 — Monthly revenue report
 
- **Problema:** `page_size` y `offset` se interpolaban directo en el
  string SQL — riesgo de inyección si estos valores llegaran a venir de
  un input no confiable (ej. un query param de una API pública) en vez
  de un caller interno confiable.
- **Fix:** se parametrizan `LIMIT` y `OFFSET`.
- **Nota sobre paginación:** normalmente `OFFSET` a gran escala es
  costoso (la base de datos tiene que contar y descartar todas las filas
  anteriores al offset). Pero como el `WHERE` ya limita el resultado a
  los últimos 12 meses, el conjunto de datos paginado es pequeño por
  diseño — así que `LIMIT/OFFSET` sigue siendo apropiado aquí. Cambiar a
  paginación por cursor agregaría complejidad sin beneficio real a esta
  escala.
---
 
## Índices recomendados
 
Actualmente solo existen las primary keys. Para soportar las queries
optimizadas, se recomienda:
 
- `orders(user_id)` — acelera el `LEFT JOIN` de la Query 1.
- `orders(status, created_at)` (índice compuesto) — acelera el filtro de
  `status = 'paid'` combinado con el rango de fecha en la Query 5, y el
  filtro de `status = 'paid'` en las Queries 2 y 3.
- `order_items(product_id)` — acelera el join en la Query 2.
- `order_items(order_id)` — acelera el join en las Queries 2 y 3.
- `products(category_id)` — acelera el join hacia `categories` en varias
  queries.
- `categories(name)` — acelera el filtro `WHERE c.name = %s` en la
  Query 3.
- **Full-text index sobre `products(name, description)`** — la mejora
  real de fondo para la Query 4. Un `LIKE '%keyword%'` con comodín al
  inicio nunca puede usar un índice B-tree estándar de forma eficiente;
  la solución de producción es un índice full-text (ej. `FULLTEXT` en
  MySQL, o `GIN`/`tsvector` en PostgreSQL) junto con la sintaxis de
  búsqueda de texto correspondiente del motor (`MATCH ... AGAINST`,
  `to_tsquery`, etc.), en vez de `LIKE`.