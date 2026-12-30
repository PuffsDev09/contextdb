# ContextDB · Diseño v0.1

Memoria de proyectos que puedes retomar con otra cuenta o asistente. El primer objetivo es que una segunda sesión recupere la última decisión, su motivo y la tarea pendiente sin recibir toda la conversación.

**Estado:** fase 1, especificación. Todavía no hay aplicación ejecutable. El entorno de Windows y los accesos a GitHub se comprueban por separado.

## Cómo empezar en Windows

Extrae la carpeta contextdb y ábrela como raíz en Codex. Si ya hay un repositorio con archivos propios, integra los documentos revisando diferencias. Mantén las memorias reales en otra carpeta privada, contextdb-memory.

1. Lee los [requisitos](docs/REQUIREMENTS.md) y el [recorrido de una sesión](docs/WORKFLOWS.md).
2. Consulta la [arquitectura](docs/ARCHITECTURE.md) y el [formato de memoria](docs/MEMORY_SCHEMA.md).
3. Usa el [plan de implementación](docs/ROADMAP.md) y los [criterios de prueba](docs/TESTING.md). Las [reglas para Codex](AGENTS.md) se aplican al repositorio de código.

## Primer encargo para Codex

> Lee AGENTS.md y docs/ROADMAP.md. Ejecuta únicamente la fase 2. Comprueba primero Python 3.12 y Git en mi entorno. Respeta mis archivos existentes. Crea el paquete, la CLI mínima y las pruebas de arranque. Ejecuta las comprobaciones indicadas y reporta comandos, resultados y bloqueos. No crees repositorios remotos ni subas datos.

## Caso guía

Una IA registra que el envío gratuito empieza en S/ 150 y que falta probar el límite. El usuario cambia el mínimo a S/ 180. Otra IA pregunta por la regla actual y debe recuperar S/ 180, con su fuente. S/ 150 solo aparece al pedir el historial. Todos los datos de este caso son ficticios.
