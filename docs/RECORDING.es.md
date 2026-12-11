# Grabación de demostraciones del producto

Desde la raíz del repositorio, ejecuta:

```sh
.venv/bin/python scripts/record/record.py --clip chat-rag --lang en --out docs/assets/media
.venv/bin/python scripts/record/record.py --all --lang es --out docs/assets/media
```

Se requiere Python 3.11 o posterior con las dependencias del proyecto, Node
con las dependencias de la PWA y Chromium de Playwright, VHS para las
grabaciones de terminal y FFmpeg con H.264 y VP9. Para generar WebP animados,
usa FFmpeg con `libwebp_anim` o Pillow con soporte de WebP. Instala primero las dependencias que requiera tu versión de VHS, como
`ttyd`. Ollama debe estar disponible en `127.0.0.1:11434` con
`qwen3.5:4b` y `qwen3-embedding:0.6b` ya descargados. La herramienta no
instala dependencias ni descarga modelos de Ollama. El clip de llamada
puede descargar su modelo de voz en el directorio temporal, como se
describe más abajo.

| Clip | Contenido |
| --- | --- |
| `chat-rag` | Una pregunta sobre la colección de ejemplo y su tarjeta de fuentes |
| `index` | Selección de la carpeta de ejemplo, progreso y resultado de la indexación |
| `agent-approval` | Lectura de la guía, revisión y autorización de un comando exacto de solo lectura y su resultado |
| `agent-web` | Autorización de una búsqueda web y luego de la lectura de una página. `RECORD_WEB=0` graba `web_fetch` de `https://example.com` |
| `pair` | Generación de un código de un solo uso en el servidor temporal |
| `voice-call` | Una frase por un micrófono simulado, una respuesta con su indicador de voz, la transcripción y el audio de la respuesta cuando se captura |
| `tui` | Agente a pantalla completa, respuesta en streaming, modos con Shift+Tab, paleta, mención de archivo y un comando autorizado |
| `cli-research` | Investigación local de profundidad uno hasta la respuesta con su cita |
| `cli-agent` | Edición de la lista de ejemplo en la interfaz clásica, previa autorización |
| `cli-doctor` | Diagnóstico y estado de la instalación temporal, no del producto instalado |

El navegador graba a 1280 × 720. Los guiones de terminal están en
`scripts/record/tapes/`. Las instrucciones y los datos de ejemplo son fijos,
pero los resultados y tiempos de inferencia pueden variar. Primero se acortan
las pausas sin cambios visuales. Si es necesario, se acelera el clip completo
para ajustarlo a 30 segundos. Cada grabación correcta genera MP4 con H.264,
WebM con VP9, una portada JPEG y un WebP animado en `<out>/<lang>/`.
El límite es de 4 MB para cada MP4 y WebM, y de 3 MB para WebP. El manifiesto
agrupa las entradas por clip y luego por idioma. Los intentos fallidos
conservan los archivos publicados previamente.

Cada intento muestra y conserva su directorio `mktemp -d`, con la copia del
código, los datos de ejemplo, el almacenamiento, los registros y los videos
originales. La herramienta inicia un servidor temporal y, para la PWA, una
pasarela separada. Ambos escuchan únicamente en la interfaz local. No usa ni
detiene los servicios de TrinaxAI instalados. En caso de error, consulta
`backend.log`, `gateway.log`, `pwa-build.log` y `failure.png`, cuando estén
disponibles. Se requieren permisos para abrir puertos locales y conectarse
a Ollama. En un lote, los fallos producen un código de salida distinto de
cero. Si se omite un clip solicitado de forma individual, el código es 77.

El clip web usa el proveedor DuckDuckGo predeterminado, sin clave de API.
Muestra la autorización de la búsqueda y después la de la lectura de una
página. `RECORD_WEB=0` omite la búsqueda en vivo y graba `web_fetch` de
`https://example.com`. Si la sonda o la búsqueda en vivo quedan bloqueadas,
la sonda se reintenta una vez y el clip graba esa misma lectura de
`example.com`. `RECORD_WEB_MODE` lo define la herramienta en cada intento
(`search` o `fetch`).

Para el modo llamada, `say` de macOS prepara la muestra del micrófono.
`RECORD_STT_MODEL` apunta a un directorio de un modelo faster-whisper ya
descargado y la herramienta lo copia al directorio temporal. Si no está
definido, en Apple Silicon se usa `mlx-whisper`: la herramienta descarga
`mlx-community/whisper-small-mlx` en el directorio temporal y la instalación
temporal usa esa copia. El directorio personal aislado no lee la caché de
Hugging Face del usuario. Si se captura la respuesta hablada, el MP4 y el
WebM incluyen ese audio, comprimido en el tiempo junto con la imagen. La
portada y el WebP animado siguen sin audio.

Las variables exclusivas de la grabación usan el prefijo `RECORD_`. Quien
opera la herramienta define `RECORD_WEB` y `RECORD_STT_MODEL`. La
herramienta define, para un intento, `RECORD_WEB_MODE`, `RECORD_URL`,
`RECORD_API`, `RECORD_WORKSPACE`, `RECORD_LANG`, `RECORD_MODEL`,
`RECORD_CLIP`, `RECORD_PROMPT`, `RECORD_FETCH_PROMPT`,
`RECORD_PYTHON_FETCH`, `RECORD_SCRATCH`, `RECORD_MIC` y
`RECORD_PLAYWRIGHT`.
