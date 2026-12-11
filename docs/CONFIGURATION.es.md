<h1 align="center">
  <a href="https://www.trinaxai.app/"><img src="../chat-pwa/public/logo.webp" alt="TrinaxAI" width="144" valign="middle"></a> · ⚙️ Configuración
</h1>

<p align="center">
  <a href="https://github.com/TrinaxCode/TrinaxAI"><img src="https://img.shields.io/github/stars/TrinaxCode/TrinaxAI?style=flat&amp;label=%E2%98%85&amp;color=006bbd" alt="GitHub stars"></a>
  <a href="https://github.com/TrinaxCode/TrinaxAI/releases/tag/v1.5.2"><img src="https://img.shields.io/badge/version-1.5.2-006bbd" alt="Stable release: 1.5.2"></a>
  <a href="https://github.com/TrinaxCode/TrinaxAI/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/TrinaxCode/TrinaxAI/ci.yml?branch=main&amp;label=CI" alt="CI status"></a>
  <a href="https://github.com/TrinaxCode/TrinaxAI/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0--or--later-006bbd" alt="License: AGPL-3.0-or-later"></a>
  <img src="https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-4493F8?style=flat-square" alt="Supported platforms: macOS, Windows, and Linux">
</p>

<p align="center"><sub><a href="CONFIGURATION.md">English</a> · <strong>Español</strong></sub></p>
<p align="center"><sub><a href="https://www.trinaxai.app/">Sitio web</a> · <a href="README.es.md">Documentación</a> · <a href="../README.es.md">Inicio</a> · <a href="CHANGELOG.es.md">Cambios</a></sub></p>

TrinaxAI lee configuración de variables de entorno y del archivo `.env` de la raíz. Copia la plantilla y cambia solo lo necesario:

```bash
cp .env.example .env
```

No confirmes `.env`, certificados ni tokens. Los valores de esta guía son los predeterminados de la rama actual; [`.env.example`](../.env.example) es la plantilla ejecutable. Si un cambio de configuración provoca un fallo, empieza por la [guía de solución de problemas y recuperación](TROUBLESHOOTING.es.md) antes de cambiar más variables.
El [inventario canónico de variables de entorno](ENVIRONMENT_VARIABLES.es.md)
reúne todas las variables `TRINAXAI_*` y `VITE_TRINAXAI_*` admitidas.

## Cómo se carga

- El backend carga `.env` desde la raíz del repositorio.
- `service_manager.py` pasa el entorno a la API, Ollama y la PWA.
- Las variables `VITE_*` se incorporan al bundle durante `npm run build`; reconstruye la PWA tras cambiarlas.
- Las preferencias elegidas en la PWA se guardan con claves `tc-*` y pueden sobrescribir sus modelos de interfaz sin modificar `.env`.
- La CLI tiene un TOML independiente; consulta [CLI_REFERENCE.es.md](CLI_REFERENCE.es.md).

## Grupos principales

| Grupo | Variables |
|---|---|
| Hardware | `TRINAXAI_PROFILE` (`8gb`, `16gb`, `32gb`, `64gb`, `128gb`; autodetectado desde CPU/RAM/GPU), `TRINAXAI_PERFORMANCE_MODE` (`fast`, `balanced`, `quality`) |
| Razonamiento | `TRINAXAI_THINKING_MODE` (valor de respaldo del backend cuando un cliente omite `think`; la investigación web de profundidad 1 lo desactiva por defecto salvo que `think` sea explícito) |
| Modelos | `TRINAXAI_MODEL_GENERAL`, `TRINAXAI_MODEL_CODE`, `TRINAXAI_MODEL_DEEP`, `TRINAXAI_MODEL_FAST`, `TRINAXAI_AUTO_ROUTE` |
| Ollama | `OLLAMA_BASE_URL`, `TRINAXAI_NUM_CTX`, `TRINAXAI_NUM_THREAD`, `TRINAXAI_KEEP_ALIVE`, `TRINAXAI_TIMEOUT` |
| Embeddings | `TRINAXAI_EMBED_PRESET`, `TRINAXAI_EMBED`, `TRINAXAI_EMBED_DIMS`, `TRINAXAI_EMBED_WORKERS`, `TRINAXAI_EMBED_BATCH`, `TRINAXAI_EMBED_KEEP_ALIVE` |
| Recuperación | `TRINAXAI_SIMILARITY_TOP_K`, ajustes de fusión/rerank, TTL de recuperación y el LRU acotado de combinaciones de recuperadores |
| Indexación | `TRINAXAI_INDEX_DIR`, `TRINAXAI_SOURCE_ID`, `TRINAXAI_INDEX_APPEND`, bloqueo/timeouts, límites de chunks y subidas |
| Red | `TRINAXAI_HOST`, `TRINAXAI_PORT`, `TRINAXAI_RAG_HTTPS`, `TRINAXAI_CORS_ORIGINS` |
| Seguridad | Credenciales admin/de dispositivo, registro y secreto de pairing, HMAC del gateway, raíces y aislamiento del agente, límites de tasa y escapes inseguros |
| Proxy PWA | Destinos loopback, allowlist y límite de tasa de Ollama, lock/cola de inferencia compartidos, bases y modelos `VITE_TRINAXAI_*` |
| Voz | `TRINAXAI_VOICE_STT_BACKEND`, `TRINAXAI_VOICE_STT_MODEL`, `TRINAXAI_VOICE_MLX_MODEL`, dispositivo/tipo de cómputo de faster-whisper, motor TTS, límites de audio/texto |

## Perfil y rendimiento

| Variable | Predeterminado | Valores / efecto |
|---|---:|---|
| `TRINAXAI_PROFILE` | autodetectado | `8gb`, `16gb`, `32gb`, `64gb`, `128gb`; se deriva de CPU/RAM/GPU y puede sobrescribirse. |
| `TRINAXAI_PERFORMANCE_MODE` | `fast` | `fast`, `balanced`, `quality`; cambia recuperación y chunking. |
| `TRINAXAI_THINKING_MODE` | `1` | Valor predeterminado del backend cuando un cliente no envía `think`; `0` desactiva el razonamiento. La investigación web de profundidad 1 lo desactiva por defecto para reservar la salida del modelo a la respuesta; `think` explícito prevalece. |
| `TRINAXAI_NUM_CTX` | según perfil | Ventana de contexto del LLM. |
| `TRINAXAI_NUM_THREAD` | `min(8, núcleos de CPU)` | Hilos CPU por solicitud. Nunca por encima de tus núcleos: pasarse hace las respuestas varias veces más lentas. |
| `TRINAXAI_KEEP_ALIVE` | según perfil/modo | Tiempo que el modelo de chat permanece cargado (`0s`, `15m`, etc.). |
| `TRINAXAI_TIMEOUT` | `300` | Timeout de solicitudes a Ollama, en segundos. |
| `TRINAXAI_AGGRESSIVE_QUANT` | `0` | Activa el perfil de cuantización agresivo. |

El backend detecta modelo/núcleos de CPU, RAM, GPU y VRAM, y guarda la instantánea en `storage/hardware_profile.json`. Deja `TRINAXAI_PROFILE` sin definir para usar el perfil automático. La recomendación de modelos también usa la VRAM: una GPU dedicada recibe modelos que caben en ella y una GPU débil con mucha RAM mantiene un modelo orientado a CPU/RAM.

## Modelos y Ollama

| Variable | Valor de ejemplo | Propósito |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | URL usada por el backend. |
| `TRINAXAI_MODEL_GENERAL` | `gemma4:e4b` | Conversación general del perfil `16gb`; mejor calidad conversacional en CPU. |
| `TRINAXAI_MODEL_CODE` | `gemma4:e4b` | Código y tareas técnicas. |
| `TRINAXAI_MODEL_DEEP` | `gemma4:e4b` | Consultas complejas del perfil `16gb`. |
| `TRINAXAI_MODEL_FAST` | `qwen3.5:2b` | Consultas breves del perfil `16gb`. |
| `TRINAXAI_AUTO_ROUTE` | `1` | Selección heurística entre los modelos anteriores. |
| `TRINAXAI_LLM` / `TRINAXAI_LLM_HEAVY` | según perfil | Fallback cuando el auto-router está desactivado. |

Los nombres deben coincidir con `ollama list`. Descarga manualmente un modelo con `ollama pull NOMBRE`.

## Reglas operativas importantes

- Cambiar el modelo o las dimensiones de embeddings, o la estrategia de chunking, exige una reindexación completa. Haz backup de `storage/` antes. Una recarga simple del índice solo refresca en memoria una generación publicada; no reconstruye vectores.
- Cada raíz sincronizada recibe un `source_id` estable. La sincronización normal solo elimina
  los archivos ausentes de esa raíz; otra raíz de la colección permanece intacta.
  `TRINAXAI_INDEX_APPEND=1` conserva las entradas ausentes incluso en la raíz seleccionada.
- El reranking requiere `requirements-rerank.txt` y bastante más RAM.
- OCR es opcional. El OCR de PDF rasterizados también necesita dependencias Python y del sistema compatibles; la extracción de PDF sigue funcionando sin OCR.
- CORS no es autenticación. FastAPI y Ollama administrados se enlazan a loopback; el
  gateway PWA es la única frontera expuesta a la LAN. Deja
  `TRINAXAI_UNSAFE_BIND_BACKEND=0`, bloquea los puertos directos 3333/11434 y usa una VPN.
- `/api/rag` del mismo origen reenvía una identidad de peer firmada con el secreto
  HMAC de la instalación. `/api/ollama` es una fachada estrecha por método/ruta, no un
  proxy genérico; el uso remoto exige la credencial configurada y participa en el lock
  de inferencia entre procesos.
- Las lecturas protegidas que no vienen de loopback requieren un token de dispositivo emparejado con el
  scope exacto `chat`, `read_private` o `web`, o una credencial de administrador.
  Las rutas de indexación, Agente y modificación de datos exigen un dispositivo al que el anfitrión haya concedido el
  scope `index`, `agent` o `modify` (una credencial admin por red
  no cuenta). La administración de modelos/dispositivos, los controles de ciclo de vida y la
  autoaprobación del Agente exigen loopback original verificado sea cual sea la credencial.
- Genera un código de un solo uso con `trinaxai pair start`, revisa los dispositivos con
  `trinaxai pair list` y revócalos desde el anfitrión. Un claim nuevo de la PWA recibe
  el bearer del dispositivo solo en una cookie `HttpOnly; SameSite=Strict` con alcance
  `/api`; el JSON del claim contiene metadatos del dispositivo, no un bearer. La PWA
  no persiste tokens de dispositivo nuevos en el almacenamiento del navegador. Los bearers
  legacy de la CLI siguen usando solo la cabecera `X-TrinaxAI-Device-Token`; el pairing es
  administración de capabilities de dispositivo, no un sistema de cuentas multiusuario.
- Las herramientas de archivo permanecen dentro de las raíces registradas del agente. Las llamadas de terminal exigen
  un sandbox del sistema sin red (bubblewrap en Linux, Seatbelt en macOS); los hosts no compatibles fallan cerrados salvo que el operador
  acepte explícitamente el acceso completo del usuario al host.
- La búsqueda web es opt-in. `TRINAXAI_WEB_SEARCH_PROVIDER=auto` prefiere una clave de Brave configurada (`TRINAXAI_BRAVE_SEARCH_API_KEY`), luego una URL de SearXNG (`TRINAXAI_SEARXNG_URL`) y, si no hay ninguna, usa DuckDuckGo sin credenciales. Ajusta `TRINAXAI_WEB_SEARCH_TIMEOUT` y `TRINAXAI_WEB_SEARCH_MAX_RESULTS` cuando haga falta.
- Los mismos proveedores se administran en **PWA → Configuración → Búsqueda web**. Los valores administrados solo los guarda el backend en `storage/web_search_settings.json` con modo `0600`; las respuestas GET exponen booleanos de disponibilidad, nunca claves API. La precedencia es: variables de entorno, configuración administrada y valores predeterminados. Un campo de clave vacío conserva la existente; eliminar y restablecer son acciones explícitas. Las URLs de SearXNG introducidas en la PWA deben resolver a endpoints HTTP(S) públicos o al endpoint loopback local documentado `http://127.0.0.1:8080`, y no pueden contener credenciales.

## Sonidos de la PWA

**Configuración → General → Efectos de sonido** controla todas las señales de
interfaz que no son voz. La preferencia se guarda localmente, se aplica de
inmediato y persiste tras reiniciar. Al desactivarla, el administrador central
no crea `AudioContext` ni carga o reproduce audio de señales. STT y las
respuestas habladas se controlan por separado.

**Configuración → General → Modo de razonamiento** está permitido por defecto,
pero se activa de forma adaptativa solo en tareas analíticas o complejas. Los
saludos y preguntas simples omiten esa fase para responder directamente. Cuando
el proveedor de Ollama la expone, se muestra por separado en un disclosure
accesible y se guarda junto con su duración en el historial sincronizado. Los
modelos sin ese canal responden normalmente y no muestran un panel vacío. La
preferencia `tc-thinking-mode` usa la sincronización existente del estado de la
PWA; no es un secreto de entorno.
La duración se mide desde el primer delta de razonamiento del proveedor hasta
el primer token de la respuesta final, o hasta el fin del stream si no llega
ningún token final.

## Respuestas largas y estado del stream

Cada proveedor de chat informa `stop`, `length`, `cancelled` o `error` en los
metadatos de finalización. Una respuesta `length`, o un bloque de código
Markdown sin cerrar, queda como pendiente y no como completa; la PWA puede
continuarla hasta `TRINAXAI_MAX_CONTINUATIONS` turnos automáticos (predeterminado
`2`). Al alcanzar el límite conserva la acción visible **Continuar**. Usa
`TRINAXAI_MAX_CONTINUATIONS=0` para exigir continuación manual.

`TRINAXAI_GEN_NUM_CTX_MAX` (predeterminado `16384`) es el techo duro del contexto
de generación. `TRINAXAI_GEN_NUM_CTX` y `TRINAXAI_GEN_NUM_PREDICT` son ajustes de
calibración; las reservas imposibles se rechazan en vez de desbordar en silencio
la ventana del modelo. El timeout del backend aplica a un bloqueo de lectura de
Ollama, no al tiempo total de un stream largo. La PWA usa un margen amplio para
el primer token y Search Mode permite hasta 15 minutos para dependencias,
recuperación y síntesis.

## Autorouter y modelo predeterminado

Con `TRINAXAI_AUTO_ROUTE=1`, un clasificador local determinista selecciona el modelo
general, de código, profundo o rápido configurado según la intención de la tarea y las
capacidades necesarias; no hace una solicitud extra al modelo. Un modelo explícito
compatible sigue siendo la autoridad, y las opciones no disponibles o incompatibles con
herramientas recurren a un modelo instalado apto. En el perfil normal `16gb` de CPU,
`gemma4:e4b` es el predeterminado general, de código y profundo; `qwen3.5:2b` es la
ruta rápida (saludos y consultas triviales). El benchmark incluido en el repositorio
registra la compensación de latencia medida.


| Perfil | Chat | Código (agente) | Respuestas rápidas | Embeddings |
| --- | --- | --- | --- | --- |
| `8gb` | `qwen3.5:2b` | `qwen3.5:2b` | `qwen3.5:2b` | `qwen3-embedding:0.6b` |
| `16gb` | `gemma4:e4b` | `gemma4:e4b` | `qwen3.5:2b` | `qwen3-embedding:4b` |
| `32gb` | `gemma4:26b` | `qwen3.8:27b` | `gemma4:e4b` | `qwen3-embedding:8b` |
| `64gb` | `qwen4:35b-a3b` | `flint-1.1:40b-a2b` | `gemma4:e4b` | `qwen3-embedding:8b` |
| `128gb` | `qwen3.5:122b-a10b` | `flint-1.1:40b-a2b` | `gemma4:26b` | `qwen3-embedding:8b` |

El perfil `128gb` se detecta con al menos 100 GB de RAM o memoria unificada, o 80 GiB de VRAM dedicada. Puedes elegirlo con `trinaxai setup --profile 128gb`.

La lista de modelos en la nube es opcional: `kimi-k3.1-pro:cloud`, `glm-5.4:cloud` y `deepseek-v4.1-flash:cloud`. Ejecuta `ollama signin` y selecciona explícitamente el modelo. **Los datos salen de este equipo:** se envían al proveedor el mensaje y el contexto incluidos en la solicitud. No se usan como opciones automáticas.

## Embeddings, recuperación e indexación

Si cambian el modelo de embeddings o su dimensión, el índice queda obsoleto y no se consulta. Después de reiniciar el backend con la nueva configuración, ejecuta `trinaxai index <carpeta>`: se regenerarán los vectores derivados de todas las colecciones sin modificar los archivos fuente. Los índices antiguos sin metadatos se interpretan según el valor anterior del perfil (0.6B en 8/16 GB; 4B en 32/64 GB).


| Variable | Predeterminado | Propósito |
|---|---:|---|
| `TRINAXAI_EMBED_PRESET` | según perfil | `balanced` (0.6B), `quality` (4B), `large` (8B), `lite` (`nomic-embed-text`) o `fast` (`all-minilm`). Los valores legacy `max` migran a `quality`. |
| `TRINAXAI_EMBED` | según preset | Modelo de embeddings. |
| `TRINAXAI_EMBED_DIMS` | según preset | Dimensiones; cambiarlo exige reconstruir el índice. |
| `TRINAXAI_EMBED_WORKERS` | según perfil | Solicitudes de embedding concurrentes. |
| `TRINAXAI_EMBED_BATCH` | según perfil | Nodos por lote. |
| `TRINAXAI_EMBED_KEEP_ALIVE` | según perfil | Mantiene caliente el embedder. |
| `TRINAXAI_CHUNK_SIZE` | según modo | Tamaño de fragmentos de prosa. |
| `TRINAXAI_CHUNK_OVERLAP` | según modo | Solapamiento entre fragmentos. |
| `TRINAXAI_CODE_CHUNK_LINES` | `60` | Tamaño objetivo para código. |
| `TRINAXAI_SIMILARITY_TOP_K` | según perfil | Fragmentos finales entregados al LLM. |
| `TRINAXAI_FUSION_CANDIDATES` | según perfil | Candidatos por recuperador antes de fusionar. |
| `TRINAXAI_RETRIEVER_CACHE_MAX_COMBINATIONS` | `32` | Límite LRU de combinaciones activas de colecciones. |
| `TRINAXAI_RERANK` | `0` | Activa reranking; requiere `requirements-rerank.txt`. |
| `TRINAXAI_PERSIST_DIR` | `storage/` | Carpeta del índice persistido y del estado de ejecución; útil para instancias aisladas o desechables. |
| `TRINAXAI_INDEX_DIR` | `local_sources/` del repositorio | Carpeta que usa `index.py`; déjala vacía para usar esa carpeta local. |
| `TRINAXAI_INDEX_APPEND` | `0` | Si es `1`, no elimina del índice archivos ausentes. |
| `TRINAXAI_INDEX_BATCH_SIZE` | `100` | Archivos procesados por lote. |
| `TRINAXAI_SOURCE_ID` | derivado de la raíz | Identidad estable de una raíz sincronizada independiente. |
| `TRINAXAI_INDEX_LOCK_TIMEOUT` | `60` | Segundos de espera del writer lock entre procesos. |
| `TRINAXAI_INDEX_TIMEOUT` | `3600` | Timeout del proceso indexador lanzado por la CLI. |
| `TRINAXAI_WATCH_INDEX_TIMEOUT` | `1800` | Timeout de cada indexador encolado por el watcher. |
| `TRINAXAI_WATCH_RELOAD_TIMEOUT` | `30` | Espera del watcher para que el backend recargue engines tras un indexado exitoso. |
| `TRINAXAI_WATCH_OUTPUT_MAX_BYTES` | `16384` | Cola máxima de stdout/stderr conservada por job del watcher. |

Cambiar embeddings, dimensiones o chunking exige reindexar. Recargar el índice
solo actualiza en memoria una generación publicada; no reconstruye vectores. Haz
backup de `storage/` antes. El manifest usa hash
de contenido y versión de pipeline; cada raíz tiene `source_id`, así que
sincronizar una segunda raíz en la colección no elimina la primera. Índice y
manifest se publican como generación con journal y rollback tras interrupción.

## Búsqueda web

| Variable | Predeterminado | Propósito |
|---|---:|---|
| `TRINAXAI_WEB_SEARCH_PROVIDER` | `auto` | `auto`, `duckduckgo`, `brave`, `searxng` o `disabled`. |
| `TRINAXAI_BRAVE_SEARCH_API_KEY` | vacío | Credencial de Brave Search; permanece solo en el backend. |
| `TRINAXAI_SEARXNG_URL` | vacío | URL de SearXNG con salida JSON habilitada; se aceptan endpoints HTTP(S) públicos o el endpoint local documentado `http://127.0.0.1:8080`. |
| `TRINAXAI_WEB_SEARCH_TIMEOUT` | `15` | Tiempo máximo por búsqueda saliente. |
| `TRINAXAI_WEB_SEARCH_MAX_RESULTS` | `6` | Fuentes web entregadas al modelo, entre 1 y 10. |

En `auto`, TrinaxAI prefiere Brave si hay una clave, luego SearXNG si hay una URL y finalmente DuckDuckGo sin credenciales. La consulta sale de la máquina únicamente cuando el botón del mundo está activo o el usuario pide explícitamente buscar en Internet. SearXNG puede usar el endpoint local documentado `http://127.0.0.1:8080` (o otro endpoint HTTP loopback validado en el puerto `8080`); esta excepción solo aplica al proveedor SearXNG configurado. La lectura general de páginas web sigue bloqueando credenciales y destinos privados, revalidando redirecciones y aplicando límites de bytes, texto y tiempo.

## Límites de archivos y extracción

| Variable | Predeterminado |
|---|---:|
| `TRINAXAI_MAX_FILE_BYTES` | 3 MiB |
| `TRINAXAI_DOCUMENT_MAX_FILE_BYTES` | 512 MiB |
| `TRINAXAI_UPLOAD_MAX_FILES` | `2500` |
| `TRINAXAI_UPLOAD_MAX_BYTES` | 2 GiB |
| `TRINAXAI_DOC_EXTRACT_MAX_BYTES` | 128 MiB |
| `TRINAXAI_DOC_EXTRACT_MAX_CHARS` | `120000` |
| `TRINAXAI_CHAT_ATTACHMENT_MAX_BYTES` | 512 MiB |
| `TRINAXAI_CHAT_ATTACHMENTS_MAX_BYTES` | 4 GiB |
| `TRINAXAI_CHAT_ATTACHMENTS_MAX_FILES` | `1000` |
| `TRINAXAI_OCR` | `0` |

Las subidas grandes se validan y se guardan en etapas antes de devolver un trabajo en segundo plano. `TRINAXAI_INDEX_STAGE_TIMEOUT` limita el silencio en una etapa y `TRINAXAI_INDEX_TIMEOUT` limita todo el trabajo de indexación. Los trabajos cancelados o fallidos descartan datos no publicados y pueden reintentarse mientras permanezca su fuente staged.

OCR es opcional. Además de Tesseract, la extracción rasterizada necesita dependencias Python y del sistema compatibles; si no están disponibles, la extracción de PDF continúa sin OCR.

## Red, TLS y seguridad

| Variable | Predeterminado / ejemplo | Notas |
|---|---|---|
| `TRINAXAI_HOST` | `127.0.0.1` | Conserva FastAPI detrás del gateway local. |
| `TRINAXAI_UNSAFE_BIND_BACKEND` | `0` | Escape peligroso para permitir bind no-loopback; no lo habilites en LAN compartida/Internet. |
| `TRINAXAI_PORT` | `3333` | Puerto de FastAPI. |
| `TRINAXAI_RAG_HTTPS` | `1` | HTTPS para la API administrada. |
| `TRINAXAI_CA_FILE` | autodetectado | Bundle CA explícito para HTTPS verificado desde la CLI; también detecta raíces mkcert/autofirmadas locales. |
| `TRINAXAI_CORS_ORIGINS` | orígenes PWA locales | Lista separada por comas; evita `*`. |
| `TRINAXAI_ALLOW_LAN_SYSTEM` | `0` | Variable legacy obsoleta; no concede administración del host por LAN. |
| `TRINAXAI_ADMIN_TOKEN` | vacío | Credencial para operaciones protegidas; no evita el requisito loopback para administrar el host. |
| `TRINAXAI_DEVICE_REGISTRY` | `storage/device_pairing.json` | Registro atómico modo `0600` con dispositivos/scopes y hashes con clave. |
| `TRINAXAI_DEVICE_SECRET_FILE` | `storage/.device_secret` | Clave modo `0600` para hashear códigos y tokens. |
| `TRINAXAI_DEVICE_TOKEN` | vacío | Bearer de una CLI emparejada; se envía como `X-TrinaxAI-Device-Token`. |
| `TRINAXAI_PROXY_SECRET_FILE` | `storage/.proxy_secret` | Clave HMAC privada gateway/backend, creada con modo `0600`. |
| `TRINAXAI_PROXY_TRUSTED_PEERS` | vacío | IPs/CIDR separados por comas que pueden transportar aserciones HMAC firmadas. Déjalo vacío en modo nativo; Docker Compose configura su subred privada dedicada. |
| `TRINAXAI_RATE_LIMIT_PER_MINUTE` | `30` | Capacidad del token bucket por IP verificada/bucket. |
| `TRINAXAI_RATE_LIMIT_WINDOW_SECONDS` | `60` | Segundos para recargar un bucket vacío a capacidad. |
| `TRINAXAI_TLS_VERIFY` | `0` | Validación TLS de conexiones salientes del backend. |

CORS no es autenticación. FastAPI y Ollama administrados quedan en loopback; el
gateway PWA es la frontera LAN. Bloquea 3333/11434 y usa VPN. Las lecturas
privadas remotas exigen `read_private` o una credencial admin; índice, Agente y
cambios de datos exigen un dispositivo al que el anfitrión haya concedido
`index`, `agent` o `modify`; la administración del host exige procedencia
loopback verificada.

Ejecuta `trinaxai pair start` en el host para emitir un código de un uso. Por
defecto concede `chat,read_private` y admite añadir `web` y, por dispositivo,
`index`, `agent` y `modify` (`--scopes chat,read_private,agent`); cámbialos
después con `trinaxai pair set ID --scopes ...`. Ciclo de vida, administración
de modelos/dispositivos y autoaprobación del Agente requieren loopback aunque
exista token. `trinaxai pair list` muestra el inventario y
`trinaxai pair revoke ID` invalida un equipo. Un claim nuevo de la PWA recibe el
bearer únicamente en una cookie `HttpOnly; SameSite=Strict` con alcance
`/api`; el JSON del claim contiene metadatos del dispositivo, no un bearer.
La PWA no persiste tokens nuevos en el almacenamiento del navegador. Un bearer
legacy almacenado solo se lee para la migración explícita de
`GET /v1/pairing/me` y se elimina después de una respuesta exitosa; la CLI sigue
siendo compatible mediante la cabecera `X-TrinaxAI-Device-Token`. Pairing
administra capabilities de dispositivo, no cuentas.

## PWA y proxy

| Variable | Uso |
|---|---|
| `TRINAXAI_FRONTEND_MODE` | `serve` usa el gateway Node de producción; `dev` usa Vite con HMR. |
| `TRINAXAI_FRONTEND_URL` | URL reportada/abierta por las herramientas. |
| `TRINAXAI_RAG_TARGET` | Destino del proxy `/api/rag`. |
| `TRINAXAI_OLLAMA_TARGET` | Destino del proxy `/api/ollama`. |
| `TRINAXAI_OLLAMA_PROXY_RATE_LIMIT` | Solicitudes/minuto por peer en la fachada Ollama. |
| `TRINAXAI_INFERENCE_LOCK_FILE` | Lock compartido del scheduler gateway/backend. |
| `TRINAXAI_INFERENCE_QUEUE_TIMEOUT` | Espera máxima de la cola de inferencia. |
| `VITE_TRINAXAI_RAG_BASE` | Base RAG de producción en el navegador. |
| `VITE_TRINAXAI_OLLAMA_BASE` | Base Ollama de producción. |
| `VITE_TRINAXAI_DEV_RAG_BASE` | Base RAG durante desarrollo. |
| `VITE_TRINAXAI_DEV_OLLAMA_BASE` | Base Ollama durante desarrollo. |
| `VITE_TRINAXAI_VISION_MODEL` | Modelo de visión; por defecto `gemma4:e4b` en 16GB y se descarga al primer análisis de imagen. |

`/api/rag` firma peer/método/ruta con la clave HMAC y `/api/ollama` publica una
allowlist reducida: no es proxy genérico. Los procesos comparten lock para que
chat, RAG y agente no eludan la cola. Reinicia tras runtime y recompila para
variables `VITE_*`.

## Agente

| Variable | Predeterminado | Uso |
|---|---:|---|
| `TRINAXAI_AGENT_WORKSPACE_ROOTS` | raíces indexadas + repo | Allowlist de raíces HTTP separadas por el separador de paths del SO. |
| `TRINAXAI_AGENT_HTTP_YOLO` | `0` | Autoaprobación HTTP solo en loopback real si se activa. |
| `TRINAXAI_AGENT_ALLOW_UNSANDBOXED_COMMANDS` | `0` | Escape de alto riesgo: shell con permisos completos del usuario. |

Las herramientas de archivo resuelven symlinks y rechazan escapes. El
shell se ejecuta en un sandbox del sistema sin red que solo deja el workspace escribible:
bubblewrap en Linux, Seatbelt (`sandbox-exec`, incluido en macOS) en macOS. Sin sandbox
compatible, falla cerrado salvo el opt-in explícito anterior.

## Voz

| Variable | Predeterminado | Uso |
|---|---:|---|
| `TRINAXAI_INSTALL_VOICE` | `1` | Lo escribe el instalador: `0` tras `--no-voice`. `trinaxai update` instala voz solo si no es `0`; usa `TRINAXAI_INSTALL_VOICE=1` en una actualización para añadirla. |
| `TRINAXAI_VOICE_STT_BACKEND` | `auto` | `auto` prefiere `mlx-whisper` en Apple Silicon y usa `faster-whisper` en el resto; `faster-whisper` lo fuerza en todas partes. |
| `TRINAXAI_VOICE_STT_MODEL` | `base` | Modelo local de Whisper para faster-whisper (`tiny`, `base`, `small`, `medium`, `large-v3`, `large-v3-turbo`). Si se define, MLX usa el mismo tamaño. |
| `TRINAXAI_VOICE_MLX_MODEL` | según el perfil | Modelo MLX (repositorio de Hugging Face o carpeta local). Por perfil: `8gb` → `whisper-base-mlx`, `16gb` → `whisper-small-mlx`, `32gb`/`64gb` → `whisper-large-v3-turbo`. |
| `TRINAXAI_VOICE_LOAD_TIMEOUT` | `45` | Segundos que una petición espera a la primera descarga/carga del modelo. Las descargas más largas continúan en segundo plano y la petición recibe `503` con `Retry-After`. |
| `TRINAXAI_VOICE_DEVICE` | `auto` (`cpu` en Apple Silicon) | Device de `faster-whisper`, por ejemplo `cpu`/`cuda`. |
| `TRINAXAI_VOICE_COMPUTE_TYPE` | `default` (`int8` en Apple Silicon) | Tipo de cómputo compatible con el device. |
| `TRINAXAI_VOICE_TTS_ENGINE` | autodetección | Fuerza backend TTS disponible (`piper`, `coqui`, `say`, `pyttsx3`). |
| `TRINAXAI_VOICE_MAX_AUDIO_BYTES` | 30 MiB | Máximo de audio STT. |
| `TRINAXAI_VOICE_TTS_MAX_CHARS` | `1200` | Máximo de texto TTS. |
| `TRINAXAI_VOICE_RATE_LIMIT_PER_MINUTE` | `30` | Reservado por la configuración de voz. |
| `TRINAXAI_PIPER_MODEL` | vacío | Ruta explícita a un modelo Piper. |

Las dependencias de voz se instalan por defecto con `install.sh`, `install.ps1`,
`update.sh` y `update.ps1` desde `requirements-voice.lock` (con hashes; se
regenera con el comando de `requirements-voice.txt`). Desactívalas con
`trinaxai setup --no-voice`. Los modelos se descargan al primer uso en
`storage/whisper` (faster-whisper) o `storage/whisper-mlx` (MLX). macOS habla con
`say`; Linux y Windows usan `pyttsx3`.

## Valores comunes

| Ajuste | Valor predeterminado o de la plantilla |
|---|---|
| Puertos API / PWA / Ollama | `3333` / `3334` / `11434` |
| Perfil / modo de rendimiento | `16gb` / `fast` |
| Límite de tasa | capacidad del token bucket 30, recargado en 60 segundos, por IP verificada/bucket |
| Tamaño máximo normal de archivo indexado | 3 MiB |
| Límites de documentos/subidas | 512 MiB por documento; lote de subida de 2 GiB |
| Límite de adjuntos de chat respaldados por el host | 512 MiB por archivo; 4 GiB conservados en total |
| Texto temporal extraído | 120 000 caracteres |
| Enlace de backend / Ollama | solo loopback |
| Acceso LAN protegido | scope de dispositivo coincidente (`chat`, `read_private`, `web` y, concedidos por el anfitrión, `index`, `agent`, `modify`); token admin solo para lecturas; la administración del host sigue siendo solo loopback |

## Procesamiento de archivos grandes y fallos recuperables

Las subidas reciben un identificador de trabajo después de validarse y
guardarse; la conexión HTTP no permanece abierta durante extracción y
embeddings. PDFs, chunks y embeddings se procesan en lotes acotados. La PWA
muestra etapa persistida, tiempo, actividad reciente, páginas, chunks y lotes;
si una etapa no tiene denominador exacto se muestra como indeterminada. Los
timeouts `TRINAXAI_INDEX_STAGE_TIMEOUT` y `TRINAXAI_INDEX_TIMEOUT` son
configurables. Cancelar o fallar descarta generaciones no publicadas y limpia
temporales; los trabajos elegibles se pueden reintentar.

Search Mode informa proveedor deshabilitado/bloqueado, timeout o falta de
fuentes. RAG informa índice/modelo ausente, SSE interrumpido o timeout del primer
token. Son errores recuperables: la interfaz sale de espera, conserva la
conversación y permite reintentar; nunca inventa un resultado silencioso.

## Diagnóstico de configuración

```bash
trinaxai config
trinaxai doctor --strict --json
curl -k https://localhost:3333/health
```

Si una variable parece no aplicarse, confirma si es de runtime o build-time, reinicia los servicios y revisa que se esté cargando el `.env` de la instalación correcta.
