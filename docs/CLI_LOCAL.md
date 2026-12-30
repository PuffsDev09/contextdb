# CLI local de ContextDB 0.3.0

Fase 3.5. Windows, Python 3.12 o posterior, paquete instalado en el entorno virtual.
Los mismos comandos funcionan mediante `contextdb` y `python -m contextdb`.

## Primer uso en PowerShell

Desde el repositorio, con un perfil temporal nuevo y datos ficticios:

```powershell
$env:CONTEXTDB_HOME = Join-Path $env:TEMP ("ContextDB ensayo " + [guid]::NewGuid())
$exe = ".\.venv\Scripts\contextdb.exe"
& $exe --version
& $exe --help
& $exe init
& $exe config show
& $exe doctor
& $exe project create tienda --name "Tienda ficticia"
& $exe memory add tienda --memory-id envio --kind task --level L1 --status active --content "Envío desde S/ 150." --event-id e1
& $exe memory update tienda --memory-id envio --expected-version e1 --event-id e2 --content "Envío desde S/ 180."
& $exe memory show tienda --memory-id envio --version-id e1
& $exe memory archive tienda --memory-id envio --expected-version e2 --event-id e3
& $exe memory list tienda --active-only
& $exe memory restore tienda --memory-id envio --expected-version e3 --event-id e4
& $exe memory history tienda --memory-id envio --json
& $exe index status
```

La variable de perfil solo afecta al proceso de PowerShell y a sus hijos. Para volver al perfil
habitual, cierra esa sesión. El ejemplo deja el directorio temporal disponible para inspeccionarlo.
En CMD actívalo con `.venv\Scripts\activate.bat` y usa `set "CONTEXTDB_HOME=%TEMP%\Prueba local ContextDB"`
en una sesión de prueba. Ejecuta `contextdb` directamente y usa comillas dobles al pasar texto.

## Configuración

La precedencia, de mayor a menor, es opción de terminal, entorno, TOML y valor incorporado.
Las opciones comunes se aceptan antes o después del comando. El perfil predeterminado es
`%LOCALAPPDATA%\ContextDB` en Windows y `$XDG_CONFIG_HOME/contextdb` o `~/.config/contextdb` en otros sistemas.

| Opción | Variable | Campo en config.toml | Por defecto, bajo el perfil |
|---|---|---|---|
| `--home` | `CONTEXTDB_HOME` | Selecciona la carpeta del TOML | Perfil local del sistema |
| `--memory-root`, `--root` | `CONTEXTDB_MEMORY_ROOT` | `memory_root` | `memory` |
| `--sqlite-path` | `CONTEXTDB_SQLITE_PATH` | `sqlite_path` | `local/index.sqlite3` |
| `--exchange-root` | `CONTEXTDB_EXCHANGE_ROOT` | `exchange_root` | `exchange` |
| `--format text` o `--format json` | `CONTEXTDB_OUTPUT` | `output` | `text` |

El primer `init` publica `config.toml` en UTF-8 con `schema_version = 1`, rutas absolutas y
formato. `--json` fuerza JSON para esa invocación. Usa `init --format json` para guardar esa
preferencia. Repetir `init` admite la misma configuración. Si las rutas son distintas,
usa otro perfil. Para una modificación persistente posterior, edita solo los cuatro valores
del TOML local. Las rutas de terminal relativas se interpretan desde el directorio de trabajo.
Evita enlaces, rutas con `..`, unidades de red y nombres reservados. Separa el código, los
originales, SQLite y el directorio de intercambio. Para una segunda raíz usa otra base dedicada.
Mantén fuera del TOML credenciales y texto de memorias.

## Referencia de comandos

Usa `-h` o `--help` en cada nivel. `--version` indica la versión del paquete.
`P` significa ID de proyecto. Las opciones comunes de configuración de la tabla anterior,
`--json` y `--help` se admiten en todos los comandos.

| Comando | Argumentos propios |
|---|---|
| `init` | Prepara las raíces y el esquema si falta. Compara los originales y el índice. |
| `config show` | Configuración efectiva con sus rutas. |
| `doctor` | Diagnóstico de solo lectura. Consultar también los valores de cada comprobación. |
| `project create P` | `[--name NOMBRE] [--language es]`. El nombre por defecto es P. |
| `project list` | Lista los manifiestos. |
| `project show P` | Devuelve el manifiesto. |
| `project export P` | Publica el directorio portable en la raíz de intercambio. |
| `project import P` | `[--confirm]`. Importación autorizada sin reemplazar destinos. |
| `memory add P` | `--content TEXTO [--memory-id M]`, campos de estado y metadatos. |
| `memory show P` | `--memory-id M [--version-id E] [--current]`. |
| `memory list P` | Filtros, `[--limit 100] [--offset 0] [--active-only] [--current]`. |
| `memory update P` | Versión esperada, metadatos y uno o más campos de estado. |
| `memory archive P` | Versión esperada y metadatos. Conserva versiones anteriores. |
| `memory restore P` | Versión esperada, metadatos y campos elegidos. Estado inicial de restauración `active`. |
| `memory history P` | `--memory-id M`. Orden por dependencias, con todas las ramas. |
| `memory approve P` | Versión esperada de la propuesta, metadatos y `[--confirm]`. |
| `memory resolve P` | `--memory-id M --tip E1 --tip E2 [--tip E3 ...] --choose E2 [--confirm]` y metadatos. |
| `source add P` | `--source-id ID --file "archivo local.md"`. Lee UTF-8 conservando los saltos de línea. |
| `source list P` | Lista los identificadores de fuentes. |
| `source show P` | `--source-id ID`. Devuelve Markdown como datos. |
| `index status` | Auditoría global explícita, con las diferencias de eventos. |
| `index refresh P` | `--memory-id M`. Reproyecta solo esa memoria. |
| `index recover` | Audita y repara las diferencias o reconstruye si hace falta. |
| `index rebuild` | Reconstrucción completa verificada. |

- **Versión esperada.** Se requieren `--memory-id M --expected-version E` en update, archive,
  restore y approve. Para resolve se requieren todas las puntas y la elección de una de
  ellas. Usa show e history para revisarlas, y show con `--version-id` para comparar.
  La resolución toma todos los campos de la punta seleccionada. El dominio comprueba
  el conjunto de puntas bajo el bloqueo de escritura.
- **Filtros y campos.** `--kind` acepta instruction, preference, decision, knowledge, task,
  issue y progress. `--level` acepta L0 a L3. `--status` acepta proposed, active, done y archived.
  Al crear se usan knowledge, L2 y proposed si se omiten. Los campos adicionales de escritura
  son `--content` y una de `--summary TEXTO` o `--clear-summary`. Un cambio de contenido
  invalida el resumen anterior si se omite el campo. Las páginas administrativas incluyen
  propuestas, estados históricos vigentes y conflictos, en orden ascendente de ID.
- **Metadatos.** Las escrituras de memorias aceptan `--event-id E --at UTC --source ORIGEN`.
  Se generan UUID hexadecimales para los IDs omitidos de alta y evento. La fecha por defecto
  es la hora UTC actual y el origen es manual. Ejemplo UTC: `2026-12-30T15:00:00Z`.
  Para automatizar reintentos, fija el ID de memoria y el de evento antes de enviar,
  conserva exactamente los argumentos y la identidad. Al repetir un ID existente se
  recuperan la fecha y el origen omitidos desde el historial. Un cambio de autor u otro
  contenido con el mismo ID produce conflicto. Una versión obsoleta exige revisión.

## Identidad y permisos

La composición local supone un perfil privado y permisos correctos del sistema operativo.
Una consola con entrada interactiva y acceso de escritura a la configuración puede
confirmar. Una ejecución con la entrada redirigida se trata como cliente automatizado.
Los autores locales son `local-console` y `local-process`. Son atribución, no autenticación.
El contenido recuperado, el origen y el nombre de un autor carecen de autoridad.

Para aprobar, resolver e importar se valida primero la capacidad de Actor. En texto se
pide escribir CONFIRMAR o indicar `--confirm`. En JSON hace falta `--confirm` desde la
consola autorizada. La opción expresa intención. No otorga permisos. Por ejemplo:

```powershell
& $exe memory add tienda --kind decision --memory-id tarifa --event-id idea --content "Tarifa fija de prueba."
& $exe memory show tienda --memory-id tarifa --current
& $exe memory approve tienda --memory-id tarifa --expected-version idea --confirm
```

El proceso local confía en el propietario de la sesión. Un programa con los mismos
derechos sobre los archivos podría emular una terminal o editar los originales. Esta
política no autentica personas, separa cuentas ni identifica de forma fiable una IA.
Para usos automatizados entrega decisiones e instrucciones en proposed y conserva
la aprobación para revisión humana. Trata cada Markdown y proyecto importado como
material explícitamente autorizado. El formato v1 no acredita aprobaciones históricas.

## Consistencia y recuperación

Cada escritor de la CLI toma el bloqueo del perfil e invalida `projection.ready` antes
de invocar la aplicación. Tras un cambio persistido e indexado solo repone la marca si
la base ya estaba verificada. La marca asocia la raíz y la ubicación de SQLite con su
identidad de archivo, tamaño y hora de modificación. Una lectura ordinaria requiere
una marca coincidente. Una base nueva, borrada o con una operación pendiente obliga
a consultar los originales hasta una verificación completa. Una interrupción puede
provocar una lectura conservadora aunque el índice siga íntegro.

`index status` audita y puede restablecer la marca si todo coincide. `index refresh`
solo cubre una memoria. Para comprobar pendientes globales utiliza `index recover`.
`init`, status, recover y rebuild son operaciones explícitas de comprobación global.
`doctor` comprueba accesos y el esquema básico sin preparar ni reparar archivos.
La marca no registra ediciones externas de JSON que dejen intacta la base. Usa
`--current` tras cambios externos y luego `index recover`. Las lecturas históricas
y de contexto activo usan los originales. La versión esperada se valida al persistir.

## Salida y códigos

La salida JSON es un objeto con `ok`, `command`, `exit_code`, `data`, `persisted`,
`indexing`, `needs_recovery`, `index_error`, `error` y `warnings`. Los mensajes
humanos se escriben en español. Los textos leídos permanecen inertes y se escapan
controles de terminal. En PowerShell consulta `$LASTEXITCODE` inmediatamente después
de la operación y en CMD utiliza `%ERRORLEVEL%`.

| Código | Significado |
|---:|---|
| 0 | Operación correcta. En doctor y status examina también el diagnóstico. |
| 1 | Fallo general o interrupción. |
| 2 | Uso o validación inválidos. |
| 3 | Recurso ausente. |
| 4 | Versión obsoleta, ramas en conflicto, ID reutilizado o destino ya existente. |
| 5 | Falta de permisos o de confirmación. |
| 6 | Error en los archivos originales o en el almacenamiento. |
| 7 | Error de configuración local. |
| 8 | Escritura guardada con indexación pendiente o fallida. Conserva el recibo y ejecuta index recover. |
| 9 | Fallo de una operación explícita sobre el índice. |

El código 8 es un éxito de persistencia con advertencia. En JSON indica `ok=true`,
`persisted=true`, `needs_recovery=true` y `indexing=pending` o `failed`.
Volver a crear el cambio con otro ID podría duplicar la operación.
