# Flujos de trabajo

## Crear y retomar

1. El usuario crea un proyecto. Validar su ID, crear el manifiesto y registrar objetivos y reglas como L0. Si el proyecto existe, abrirlo sin sobrescribirlo.
2. Al iniciar sesión, el cliente elige un proyecto autorizado. Si hay sincronización configurada, comprobar cambios remotos. Sin red, mostrar la última sincronización conocida y continuar localmente.
3. Devolver L0 y los avances y tareas L1 que quepan. Indicar si se omitieron elementos. El cliente puede pedir más detalle con el identificador correspondiente.

## Recuperar y comprimir

1. Recibir proyecto, consulta y presupuesto para la memoria. Filtrar por proyecto, vigencia y permisos. Usar L2 para conocimiento y decisiones. L3 reúne las fuentes y el historial consultables explícitamente.
2. Con RAG disponible, buscar en el índice del proyecto y validar cada versión contra los archivos. Sin modelo, permitir consultas directas por ID, tipo o nivel y avisar que la búsqueda semántica está deshabilitada.
3. Descartar referencias repetidas. Usar un resumen validado si preserva cifras, condiciones, negaciones y excepciones. Ante dudas conservar el original. Priorizar reglas obligatorias, estado pertinente y fragmentos relevantes.
4. Contar la respuesta serializada con sus referencias. Si L0 no cabe, devolver presupuesto insuficiente y el mínimo requerido. Si falta tokenizador, marcar la estimación y rechazar el modo de límite estricto.
5. Devolver fuente y versión de cada resultado. Si falta evidencia, informar que no se encontró una respuesta.

## Guardar, corregir y cerrar

El cliente envía un cambio con autor, origen y versión. Comprobar si ya se aplicó, validar y anexar según el [esquema](MEMORY_SCHEMA.md). Reindexar solo el contenido afectado. Si otra sesión se adelantó, devolver la versión actual para revisión. La similitud de textos por sí sola nunca autoriza fusionar decisiones.

Guardar avances importantes al producirse. Al cerrar, si el cliente lo solicita, registrar pendientes y resumen de sesión, sin duplicar eventos. El cierre de una ventana puede ocurrir sin aviso.

## Sincronizar y recuperar

Crear un commit local de archivos permitidos. Consultar el remoto, integrar en una copia temporal y validar el historial. Si aparecen conflictos, conservar los cambios de ambos lados y solicitar una resolución. Publicar sin forzar. Ante rechazo por cambios remotos volver a consultar. Si falta red conservar pendientes, si falla la autenticación solicitar reconexión. Marcar sincronizado solo al confirmar el remoto.

En otro equipo, clonar el repositorio privado, validar manifiestos, reconstruir SQLite y regenerar FAISS con el mismo modelo. Probar una consulta conocida antes de habilitar escrituras.

## Contrato propuesto para el cliente MCP

| Operación | Entrada esencial | Salida |
|---|---|---|
| list_projects | sesión autorizada | proyectos visibles |
| create_project | project_id, name, language | manifiesto |
| get_context | project_id, budget | contexto, referencias, conteo y omisiones |
| search_memory | project_id, query, budget | fragmentos vigentes y fuentes |
| save_memory | evento create | ID y versión |
| update_memory | evento y expected_version, o puntas para resolve | versión o conflicto |
| get_history | project_id, memory_id | eventos en orden de dependencia |
| sync_project | project_id | estado y pendientes |
