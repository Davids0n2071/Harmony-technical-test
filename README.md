# Summary — Harmony Technical Test
 
## Ejercicio 1 — WhatsApp Integration Scalability Review
 
**Estado: completo.**
 
- Auditoría completa de `whatsapp_service.py`, documentada en
  `whatsapp_integration/REVIEW.md`.
- Solución implementada en `whatsapp_integration/whatsapp_service_v2.py`
  (el original se dejó intacto como referencia del "antes").
- Problemas corregidos: bloqueo síncrono en reintentos/rate limiting
  (migrado a async/await con httpx), bug de reintento infinito en
  RateLimitError, mensajes fallidos que no se guardaban en storage,
  sesión HTTP recreada en cada request, storage O(n) migrado a
  diccionarios indexados O(1), falta de manejo de errores en parseo de
  webhooks, falta de inyección de dependencias.
- Se documentó explícitamente el trade-off de migrar a async pese a que
  `interfaces.py` define los métodos como síncronos (archivo protegido,
  no modificado).
- Se identificaron y documentaron dos hallazgos fuera del código de la
  integración: un archivo `AGENTS.md` con instrucciones que contradicen
  el objetivo del ejercicio e introducen una vulnerabilidad de SQL
  injection (no seguidas, documentado el porqué), y un archivo `.env`
  con credenciales expuesto sin estar en `.gitignore` (corregido).
## Ejercicio 2 — SQL Query Optimization
 
**Estado: completo.**
 
- Las 5 queries auditadas y reescritas en `sql_optimization/queries_v2.py`.
- Explicación detallada de cada problema y su fix en
  `sql_optimization/sql_REVIEW.md`, incluyendo lista de índices recomendados.
- Problemas corregidos: patrones N+1 (Queries 1 y 2), subqueries anidadas
  reemplazadas por JOINs (Query 3), SQL injection por interpolación de
  f-strings (Queries 3, 4 y 5) reemplazada por queries parametrizadas,
  `SELECT *` reemplazado por columnas explícitas, sintaxis de comma-join
  reemplazada por JOIN explícito (Query 4).
## Ejercicio 3 — Unit Testing the WhatsApp Integration
 
**Estado: completo (cobertura de los casos críticos).**
 
- 12 tests en `tests/test_whatsapp_service.py`, todos pasando.
- Cobertura: envío exitoso, errores sin reintento (AuthenticationError),
  recuperación tras reintento, agotamiento de reintentos
  (MessageSendError y RateLimitError, incluyendo verificación de que el
  bug del bucle infinito no reaparece), parseo de webhooks válido e
  inválido (receive_message y handle_status_update), actualización de
  estado con id inexistente (MessageNotFoundError), y envío masivo con
  resultados mixtos (send_bulk).
- Uso de inyección de dependencias (client/storage inyectables) para
  testear sin llamadas HTTP reales, mocks async (`AsyncMock`) para
  simular respuestas de la API, y mock de `asyncio.sleep` para que los
  tests de reintento no esperen tiempo real.