# Requisitos y alcance

Objetivo inicial para un usuario con varios proyectos y asistentes. La aplicación debe funcionar localmente desde Windows. La conexión se necesita para sincronizar, descargar modelos por primera vez y usar asistentes remotos.

| ID | Comportamiento observable | Prueba |
|---|---|---|
| R01 | Crear y listar proyectos, aislar su contexto y exportar o importar archivos portables. | T01 |
| R02 | Crear, consultar, modificar y archivar registros con autor, fecha, versión y fuente. Restaurar mediante otro cambio. | T02 |
| R03 | Entregar reglas esenciales L0 y estado L1 al inicio. Cargar L2 a demanda y L3 por solicitud explícita. | T03 |
| R04 | Reducir duplicados y usar resúmenes vinculados al original. Respetar el presupuesto o indicar que resulta insuficiente. | T04 |
| R05 | Guardar solo campos modificados, bloquear escrituras obsoletas y hacer seguros los reintentos. | T05 |
| R06 | Conservar escrituras sin red y sincronizar con un repositorio privado al recuperar conectividad. | T06 |
| R07 | Reconstruir índices desde Git y seguir leyendo archivos si falla la indexación. | T07 |
| R08 | Recuperar fragmentos vigentes del proyecto por similitud semántica con referencias verificables. | T08 |
| R09 | Compartir operaciones entre terminal, MCP y API local. Permitir retomar el trabajo en otro cliente autorizado. | T09 |
| R10 | Medir tokens y precisión sobre las mismas consultas y registrar costes de mantenimiento por separado. | T10 |
| R11 | Rechazar rutas fuera del proyecto e impedir que el contenido recuperado active acciones automáticamente. | T11 |

## Límites de la primera entrega

Prioridad para B, C y D. La recuperación semántica A es un módulo opcional que se activa tras probar el núcleo. Sin caché de prompts, interfaz gráfica, SaaS, servidor público ni dependencia de un LLM externo. La sincronización automática será configurable. El usuario resuelve decisiones incompatibles.

Quedan por probar en la computadora del usuario el cliente MCP, el modelo multilingüe, el consumo de memoria y el tokenizador de cada proveedor. No se presupone acceso al historial interno de ningún asistente.
