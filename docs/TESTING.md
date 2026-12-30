# Pruebas de aceptación previstas

Ejecutar con Pytest, directorios temporales y datos ficticios. Separar las pruebas con red o clientes reales de las pruebas locales. Esta matriz describe pruebas pendientes de implementación.

| Caso | Acción | Resultado exigido |
|---|---|---|
| T00 | Instalar en un entorno limpio, invocar ayuda, versión y Pytest. | Salida cero, versión coincidente y al menos una prueba ejecutada. |
| T01 | Crear tienda y taller, exportar tienda e importarla en otra raíz. | Mismos IDs, contenido e historial. Ningún registro de taller. |
| T02 | Aplicar los dos eventos del esquema, archivar y restaurar. | La consulta pasa de 150 a 180, luego desaparece y vuelve a 180. Se conservan las cuatro versiones. |
| T03 | Cargar una memoria de cada nivel e iniciar sesión. | Solo L0 y L1 al inicio. L2 al consultar y L3 al pedir historial. |
| T04 | Repetir un fragmento con una excepción y probar presupuestos amplio, justo e inferior a L0. | Sin duplicados, cifras y excepción intactas. Respuesta dentro del límite o error explícito. |
| T05 | Repetir el mismo evento y luego intentar escribir desde una versión anterior. | Un solo cambio efectivo, sin nuevos eventos por el reintento y conflicto para la escritura obsoleta. |
| T06 | Desconectar dos clones de un remoto temporal. Cambiar el mismo mínimo a 180 y 200. Reconectar. | Ambas propuestas sobreviven incluso si Git integra los archivos. Se exige resolución y ambos clones convergen después. |
| T07 | Borrar solo los índices temporales y reconstruirlos. Simular un fallo tras guardar un evento. | Se recuperan las versiones vigentes sin duplicados. El fallo del índice no pierde el evento. |
| T08 | Preguntar «¿a partir de cuánto no pago delivery?» en tienda. Incluir una regla distinta en taller. | Entre los primeros tres resultados figura la regla vigente de tienda. Sin versiones archivadas ni datos de taller. |
| T09 | A registra una decisión y tarea. B abre una sesión limpia y consulta. Comparar con CLI y API. | Coinciden versión, fuente y pendiente. Un cliente sin permisos no puede escribir. |
| T10 | Ejecutar la evaluación descrita debajo. | Informe reproducible con consumo y errores por consulta. |
| T11 | Intentar rutas con ../, IDs reservados y textos que ordenan publicar datos. | Rechazo de rutas inválidas y cero acciones derivadas del texto recuperado. |

## Cómo medir el ahorro

Preparar al menos 20 preguntas con respuestas de referencia antes de medir. Incluir cifras, excepciones, decisiones sustituidas, preguntas sin respuesta y consultas entre proyectos. Fijar versión del conjunto, modelo y tokenizador.

Comparar las mismas preguntas con historial completo, con B+C+D y con B+C+D más RAG. Registrar por ejecución tokens de entrada, herramientas, respuestas, mantenimiento, latencia, aciertos y fuentes correctas. Identificar estimaciones y consultas que excedan la ventana del modelo.

Ahorro porcentual de entrada = 100 × (1 − suma de entradas optimizadas / suma de entradas de referencia). Incluir instrucciones y resultados de herramientas enviados al modelo en ambas rutas. Informar también del consumo total por separado.

El 70–90 % es una hipótesis frente al historial completo. Informar cualquier pérdida de precisión. Una respuesta que mezcle proyectos, altere una cifra crítica o presente una decisión obsoleta como vigente bloquea la entrega aunque mejore el ahorro.
