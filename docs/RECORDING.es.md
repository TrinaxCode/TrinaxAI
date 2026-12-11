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
instala dependencias ni descarga modelos.

| Clip | Contenido |
| --- | --- |
| `chat-rag` | Una pregunta sobre la colección de ejemplo y su tarjeta de fuentes |
| `index` | Selección de la carpeta de ejemplo, progreso y resultado de la indexación |
| `agent-approval` | Lectura de la guía, revisión y autorización de un comando exacto de solo lectura y su resultado |
| `agent-web` | Solicitud de búsqueda web, autorización y resultados |
| `pair` | Generación de un código de un solo uso en el servidor temporal |
| `voice-call` | Una frase por un micrófono simulado, una respuesta con su indicador de voz y la transcripción |
| `tui` | Chat a pantalla completa, modos con Shift+Tab, paleta de comandos y mención de archivo |
| `cli-research` | Investigación local de profundidad uno |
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

La búsqueda web está desactivada de forma predeterminada. Activa
`TRINAXAI_RECORD_WEB=1` solo si se autoriza enviar a DuckDuckGo, de forma
anónima, la consulta fija sobre la documentación de Python. Para grabar el
modo llamada, instala las dependencias opcionales de voz y configura
`TRINAXAI_RECORD_STT_MODEL` con la ruta a un modelo faster-whisper ya
descargado. La herramienta copia el modelo al directorio temporal y usa
`say` de macOS para preparar la entrada del micrófono. Playwright no graba
el audio reproducido: el clip muestra la transcripción y el indicador de voz.
