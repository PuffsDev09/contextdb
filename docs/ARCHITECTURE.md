# Arquitectura y decisiones

## Dónde vive cada dato

| Ubicación | Responsabilidad | Recuperación |
|---|---|---|
| contextdb/ | Código, contratos y pruebas | Repositorio de código |
| contextdb-memory/projects/ | Archivos JSON de cambios y fuentes Markdown aprobadas | Copia local y commits sincronizados con GitHub privado |
| Directorio de datos local del usuario | SQLite, índice FAISS por proyecto, modelos y configuración | Reconstruir desde archivos y volver a descargar modelos si faltan |

La fuente de verdad es el conjunto de archivos versionados. GitHub conserva lo que se logró subir. Perder el disco antes de sincronizar puede perder cambios locales. El estado actual se obtiene aplicando los cambios válidos de cada registro. Esta decisión evita que dos copias editables del mismo estado diverjan.

## Dependencias

CLI, servidor MCP local y FastAPI → casos de uso → dominio. Los casos de uso invocan puertos que implementan los adaptadores.

| Puerto | Contrato mínimo | Adaptador |
|---|---|---|
| MemoryStore | leer historial, anexar cambio condicionado a versión, exportar | Archivos JSON y Markdown |
| Projection | obtener estado, actualizar registro, reconstruir | SQLite |
| Retriever | indexar fragmentos modificados y buscar por proyecto | Sentence Transformers y FAISS |
| TokenCounter | contar el texto final con tokenizador identificado | Adaptador por modelo |
| Sync | consultar pendientes, integrar y publicar | Git y remoto privado |

## Consistencia y recuperación

1. Bajo bloqueo local por proyecto, validar esquema, identificador de operación y versión esperada. Escribir cada evento en un temporal del mismo volumen y renombrarlo de forma atómica.
2. Una vez persistido, actualizar las proyecciones. Si falla un índice, informar que el cambio se guardó y marcarlo para reconstrucción. Comparar los eventos con la versión indexada al reiniciar.
3. Los eventos tienen archivos independientes. Después de integrar Git, comprobar también bifurcaciones lógicas aunque Git no marque conflicto. Durante un conflicto conservar ambas ramas y excluir la decisión disputada del contexto automático.
4. Evitar subir archivos fuera de la lista permitida. Mostrar estados local, pendiente, sincronizado, conflicto o error. Registrar el último commit remoto confirmado.

## Límites de confianza

Restringir la raíz de datos y los proyectos accesibles por cliente. Para el primer cliente se propone MCP por entrada y salida estándar. FastAPI solo en la interfaz local, con autenticación para operaciones privadas. No exponer puertos a Internet como parte del prototipo. Las credenciales se mantienen fuera de las memorias y registros. Un cliente remoto requerirá validar su conexión y sus permisos por separado.
