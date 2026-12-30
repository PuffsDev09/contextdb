# Plan de implementación

Cada etapa entrega una capacidad comprobable. Registrar el resultado antes de pasar a la siguiente.

| Fase | Encargo para Codex | Criterio de salida |
|---|---|---|
| 0 · Entorno | Verificar localmente Python 3.12, Git y acceso a GitHub. El usuario inicia sesión cuando haga falta. | Versiones registradas. La autenticación puede esperar a la fase 5. |
| 1 · Diseño | Revisar contratos y ejemplos. | Ocho documentos legibles y pruebas vinculadas a requisitos. |
| 2 · Base | Crear entorno virtual, pyproject.toml, paquete src/contextdb, capas, tests, .gitignore y CLI con --help y --version. | T00 en un entorno limpio. |
| 3 · Memoria | Implementar archivos, historial, CRUD con archivo lógico, importación y proyección SQLite. | T01, T02, T05, T07 para SQLite y T11. |
| 4 · Optimización | Integrar niveles, compresión, cambios parciales y contador de tokens. | T03 a T05. |
| 5 · Git | Configurar repositorio de datos independiente, sincronización manual y automática opcional. | T06 con remoto temporal y luego prueba privada autorizada. |
| 6 · RAG opcional | Evaluar modelo multilingüe local, fragmentación e índice FAISS. | T07 y T08 con modelo local. El núcleo sigue operativo sin él. |
| 7 · Interfaces | Adaptar casos de uso a MCP y FastAPI local. | T09 con cliente de prueba y T11. |
| 8 · Integración | Conectar Codex y luego un segundo cliente o cuenta autorizada. | T09 real, dejando constancia de clientes y permisos. |
| 9 · Evaluación | Repetir pruebas desde copia limpia y medir tokens y calidad. | Informe T10 y límites conocidos. |

## Verificación prevista para la fase 2 en PowerShell

Ejecutar desde la raíz del código una vez creados los archivos de la fase 2. Si no existe el lanzador py, usar el ejecutable Python 3.12 verificado.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m contextdb --help
.\.venv\Scripts\python.exe -m contextdb --version
.\.venv\Scripts\python.exe -m pytest -q
```

La fase 2 debe poder verificarse sin credenciales de GitHub, memorias privadas ni descarga de modelos.
