# Formato de memoria v1

Archivos UTF-8. Cada proyecto usa una carpeta projects/<project_id>/ con project.json, events/<memory_id>/<event_id>.json y sources/<source_id>.md. Los identificadores son UUID o cadenas ASCII de letras minúsculas, números y guiones de 1 a 64 caracteres. Rechazar rutas, enlaces que escapen de la raíz y nombres reservados en Windows. Las fuentes son inmutables y opcionales. Guardar solo material autorizado.

## Manifiesto de ejemplo

```json
{"schema_version":1,"project_id":"tienda","name":"Tienda de prueba","language":"es"}
```

## Creación y actualización de una decisión

```json
{
  "schema_version": 1,
  "project_id": "tienda",
  "memory_id": "envio-gratis",
  "event_id": "evt-001",
  "parents": [],
  "op": "create",
  "at": "2026-12-29T15:00:00Z",
  "author": "usuario",
  "source": "entrada-manual-001",
  "changes": {
    "kind": "decision",
    "level": "L2",
    "status": "active",
    "content": "Envío gratuito desde S/ 150 inclusive.",
    "summary": "Envío gratis ≥ S/ 150."
  }
}
```

```json
{
  "schema_version": 1,
  "project_id": "tienda",
  "memory_id": "envio-gratis",
  "event_id": "evt-002",
  "parents": ["evt-001"],
  "op": "update",
  "at": "2026-12-29T16:00:00Z",
  "author": "usuario",
  "source": "entrada-manual-002",
  "changes": {
    "content": "Envío gratuito desde S/ 180 inclusive.",
    "summary": "Envío gratis ≥ S/ 180."
  }
}
```

## Reglas de validación

- Todos los campos del evento son obligatorios. at usa UTC en ISO 8601. source identifica el origen, sea una entrada manual, una sesión o un archivo autorizado. El cliente conserva event_id al reintentar.
- kind admite instruction, preference, decision, knowledge, task, issue y progress. level admite L0, L1, L2 y L3. status admite proposed, active, done y archived. content es texto no vacío. summary es opcional. Solo registros activos entran automáticamente. Las propuestas de la IA requieren confirmación para convertirse en reglas o decisiones vigentes.
- create exige cero padres y los cuatro campos de estado obligatorios. update, archive y restore exigen un padre vigente. Aplicar changes por sustitución de campos completos. Cambiar content sin summary invalida el resumen anterior. archive fija status en archived. restore recupera los valores elegidos mediante otro evento.
- La versión de un registro es el ID de su último evento válido. Para escribir, expected_version debe coincidir con ese ID. Repetir un evento idéntico devuelve el resultado previo. Reutilizar su ID con otro contenido es un error.
- Dos descendientes directos de la misma versión crean un conflicto. resolve referencia todas las puntas y contiene el estado completo elegido por el usuario. El orden depende de parents, nunca del reloj. Rechazar ciclos, padres ausentes y referencias cruzadas entre registros.
- Una referencia de lectura incluye project_id, memory_id y event_id. SQLite y FAISS nunca son necesarios para interpretar una exportación.
