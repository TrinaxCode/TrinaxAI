<h1 align="center">
  <a href="https://github.com/TrinaxCode/TrinaxAI"><img src="chat-pwa/public/logo.webp" alt="TrinaxAI" width="220" valign="middle"></a>
</h1>

<p align="center">
  <a href="https://github.com/TrinaxCode/TrinaxAI"><img src="https://img.shields.io/github/stars/TrinaxCode/TrinaxAI?style=flat&amp;label=%E2%98%85&amp;color=006bbd" alt="Estrellas en GitHub"></a>
  <a href="https://github.com/TrinaxCode/TrinaxAI/releases/tag/v2.0.0"><img src="https://img.shields.io/badge/version-2.0.0-006bbd" alt="Release estable: 2.0.0"></a>
  <a href="https://www.npmjs.com/package/trinaxai"><img src="https://img.shields.io/npm/v/trinaxai?style=flat&amp;label=npm&amp;color=006bbd" alt="Versión del paquete npm"></a>
  <a href="https://github.com/TrinaxCode/TrinaxAI/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/TrinaxCode/TrinaxAI/ci.yml?branch=main&amp;label=CI" alt="Estado de CI"></a>
  <a href="https://github.com/TrinaxCode/TrinaxAI/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0--or--later-006bbd" alt="Licencia AGPL-3.0-or-later"></a>
  <img src="https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-4493F8?style=flat-square" alt="Plataformas compatibles: macOS, Windows y Linux">
</p>

<p align="center"><sub><a href="README.md">English</a> · <strong>Español</strong></sub></p>

<p align="center">
  <strong>Un asistente privado y local para tus archivos, investigaciones y código.</strong><br/>
  Pregunta y recibe respuestas que citan el archivo de origen, indexa carpetas, deja que un agente de código trabaje en un workspace que apruebas y empareja tu móvil. Todo se ejecuta en tu propio equipo.
</p>

<h3 align="center"><a href="#instalar"><ins>Instalar TrinaxAI</ins></a> &nbsp;·&nbsp; <a href="docs/README.es.md"><ins>Documentación</ins></a></h3>

<p align="center">
  <img src="docs/assets/readme/hero.es.jpg" alt="TrinaxAI respondiendo una pregunta con fuentes citadas, con el agente pidiendo aprobación para ejecutar un comando y un código de un solo uso para emparejar otro dispositivo" width="960" />
</p>

```bash
npm install -g trinaxai@latest
trinaxai setup
```

TrinaxAI mantiene la inferencia y los datos indexados en el host configurado
salvo que elijas explícitamente un servicio remoto. Combina chat local,
generación aumentada por recuperación (RAG) con citas, investigación web
opcional, un agente de código confinado al workspace, una interfaz de terminal y
una aplicación web progresiva (PWA) instalable.

## Funciones

<table>
<tr>
<td width="38%" valign="middle">

### Pregunta a tus archivos

Pregunta en lenguaje natural y recibe una respuesta que cita el archivo de donde sale. Abre la fuente citada para comprobarla antes de confiar en la respuesta.

[Docs →](docs/CLI_REFERENCE.es.md#chat-y-consultas) · <a href="docs/assets/media/es/chat-rag.mp4">Video completo (MP4)</a>

</td>
<td width="62%">
  <a href="docs/assets/media/es/chat-rag.mp4"><picture><source srcset="docs/assets/media/es/chat-rag.webp" type="image/webp"><img src="docs/assets/media/es/chat-rag.poster.jpg" alt="Haciendo una pregunta en el chat de la PWA: la respuesta aparece en directo y muestra la tarjeta con la fuente citada" width="100%" /></picture></a>
</td>
</tr>
<tr>
<td width="38%" valign="middle">

### Indexa una carpeta

Apunta TrinaxAI a una carpeta y sigue su progreso medido paso a paso. Reindexar es incremental, así que solo se vuelve a procesar lo que cambió.

[Docs →](docs/CLI_REFERENCE.es.md#indexación-y-exploración) · <a href="docs/assets/media/es/index.mp4">Video completo (MP4)</a>

</td>
<td width="62%">
  <a href="docs/assets/media/es/index.mp4"><picture><source srcset="docs/assets/media/es/index.webp" type="image/webp"><img src="docs/assets/media/es/index.poster.jpg" alt="Seleccionando una carpeta y siguiendo el progreso de indexación hasta completar la colección" width="100%" /></picture></a>
</td>
</tr>
<tr>
<td width="38%" valign="middle">

### Un agente que pregunta primero

Un agente de código que trabaja en un workspace que apruebas. Las acciones peligrosas esperan tu Permitir o Rechazar. Su herramienta de terminal se ejecuta en un sandbox del sistema sin red (bubblewrap en Linux, Seatbelt en macOS) y permanece desactivada en Windows; las herramientas de archivos funcionan en todas las plataformas.

[Guía de seguridad →](docs/SECURITY.es.md) · <a href="docs/assets/media/es/agent-approval.mp4">Video completo (MP4)</a>

</td>
<td width="62%">
  <a href="docs/assets/media/es/agent-approval.mp4"><picture><source srcset="docs/assets/media/es/agent-approval.webp" type="image/webp"><img src="docs/assets/media/es/agent-approval.poster.jpg" alt="El agente lee un archivo, pide permiso para ejecutar un comando de shell y, tras Permitir, el comando en el sandbox muestra su salida" width="100%" /></picture></a>
</td>
</tr>
<tr>
<td width="38%" valign="middle">

### Búsqueda web y red bajo aprobación

El agente puede buscar en la web, consultar páginas públicas y ejecutar comandos de instalación o descarga, pidiendo aprobación cada vez, una acción a la vez. Los comandos de red aprobados siguen confinados al sandbox de archivos. Controla el acceso a red con `TRINAXAI_AGENT_NETWORK=ask|off`.

[Guía de seguridad →](docs/SECURITY.es.md#alcance) · <a href="docs/assets/media/es/agent-web.mp4">Video completo (MP4)</a>

</td>
<td width="62%">
  <a href="docs/assets/media/es/agent-web.mp4"><picture><source srcset="docs/assets/media/es/agent-web.webp" type="image/webp"><img src="docs/assets/media/es/agent-web.poster.jpg" alt="El agente solicita aprobación para una búsqueda web y después para leer una página pública antes de devolver el resultado" width="100%" /></picture></a>
</td>
</tr>
<tr>
<td width="38%" valign="middle">

### Modo llamada por voz

Habla con TrinaxAI en el modo llamada de la PWA con reconocimiento de voz local (`faster-whisper`, además de `mlx-whisper` en Apple Silicon) y síntesis de voz local (funciona en macOS con `say` integrado, y en Linux y Windows con `pyttsx3`, además de Piper o Coqui opcionales). Configura modelos y límites con `TRINAXAI_VOICE_*`.

[Variables de voz →](docs/ENVIRONMENT_VARIABLES.es.md#voz) · <a href="docs/assets/media/es/voice-call.mp4">Video completo (MP4)</a>

</td>
<td width="62%">
  <a href="docs/assets/media/es/voice-call.mp4"><picture><source srcset="docs/assets/media/es/voice-call.webp" type="image/webp"><img src="docs/assets/media/es/voice-call.poster.jpg" alt="Usando el modo llamada en la PWA: una pregunta hablada se transcribe, se responde con el indicador de habla y aparece en la transcripción" width="100%" /></picture></a>
</td>
</tr>
<tr>
<td width="38%" valign="middle">

### Úsalo desde tu móvil

Activa el acceso por red, genera un código de un solo uso en el host y empareja otro dispositivo. Cada dispositivo recibe solo los permisos que concedas, y puedes revocarlo después.

[Pairing LAN →](docs/NETWORK_PAIRING.es.md) · <a href="docs/assets/media/es/pair.mp4">Video completo (MP4)</a>

</td>
<td width="62%">
  <a href="docs/assets/media/es/pair.mp4"><picture><source srcset="docs/assets/media/es/pair.webp" type="image/webp"><img src="docs/assets/media/es/pair.poster.jpg" alt="Generando un código de emparejamiento de un solo uso para otro dispositivo junto con los permisos que recibirá" width="100%" /></picture></a>
</td>
</tr>
<tr>
<td width="38%" valign="middle">

### Interfaz de terminal a pantalla completa

Ejecuta `trinaxai` (o `trinaxai chat` / `trinaxai agent`) para abrir la interfaz de terminal a pantalla completa hecha con Textual, con paleta de comandos `/`, menciones de archivos `@` y modos de permisos con `Shift+Tab`. Pasa `--classic` para mantener el REPL por líneas.

[Referencia CLI →](docs/CLI_REFERENCE.es.md#chat-y-consultas) · <a href="docs/assets/media/es/tui.mp4">Video completo (MP4)</a>

</td>
<td width="62%">
  <a href="docs/assets/media/es/tui.mp4"><picture><source srcset="docs/assets/media/es/tui.webp" type="image/webp"><img src="docs/assets/media/es/tui.poster.jpg" alt="Interfaz de terminal Textual a pantalla completa mostrando una respuesta en directo, modos de permisos con Shift+Tab, la paleta de comandos slash, una mención de archivo y un comando aprobado" width="100%" /></picture></a>
</td>
</tr>
<tr>
<td width="38%" valign="middle">

### Agente de código en la terminal

Ejecuta `trinaxai agent` desde cualquier workspace para inspeccionar archivos, editar código y ejecutar comandos en sandbox tras tu aprobación, tanto en la TUI como en el REPL `--classic` o en órdenes de un solo paso.

[Flujo del agente →](docs/CLI_REFERENCE.es.md#flujo-del-agente) · <a href="docs/assets/media/es/cli-agent.mp4">Video completo (MP4)</a>

</td>
<td width="62%">
  <a href="docs/assets/media/es/cli-agent.mp4"><picture><source srcset="docs/assets/media/es/cli-agent.webp" type="image/webp"><img src="docs/assets/media/es/cli-agent.poster.jpg" alt="Ejecutando trinaxai agent en la terminal para editar un archivo del workspace tras la aprobación explícita del usuario" width="100%" /></picture></a>
</td>
</tr>
<tr>
<td width="38%" valign="middle">

### Investigación profunda desde la CLI

Ejecuta `trinaxai research` para sintetizar respuestas en varios pasos con fuentes citadas a partir de tus documentos indexados, o añade `--web` para apoyar el informe en búsqueda web.

[Referencia CLI →](docs/CLI_REFERENCE.es.md#chat-y-consultas) · <a href="docs/assets/media/es/cli-research.mp4">Video completo (MP4)</a>

</td>
<td width="62%">
  <a href="docs/assets/media/es/cli-research.mp4"><picture><source srcset="docs/assets/media/es/cli-research.webp" type="image/webp"><img src="docs/assets/media/es/cli-research.poster.jpg" alt="Ejecutando trinaxai research en la terminal y recibiendo una respuesta sintetizada con fuentes citadas" width="100%" /></picture></a>
</td>
</tr>
<tr>
<td width="38%" valign="middle">

### Comprobaciones de salud y diagnóstico

Ejecuta `trinaxai doctor` (o `trinaxai doctor --strict --json`) y `trinaxai status` para revisar la instalación, Ollama, los servicios activos, el enlace en loopback, la disponibilidad de voz, el sandbox de shell del agente y el índice de documentos.

[Ciclo de vida y diagnóstico →](docs/CLI_REFERENCE.es.md#ciclo-de-vida-y-diagnóstico) · <a href="docs/assets/media/es/cli-doctor.mp4">Video completo (MP4)</a>

</td>
<td width="62%">
  <a href="docs/assets/media/es/cli-doctor.mp4"><picture><source srcset="docs/assets/media/es/cli-doctor.webp" type="image/webp"><img src="docs/assets/media/es/cli-doctor.poster.jpg" alt="Ejecutando trinaxai doctor y trinaxai status en la terminal para revisar el estado de los servicios y las comprobaciones locales" width="100%" /></picture></a>
</td>
</tr>
</table>

<sub>Las animaciones son grabaciones reales de la app web y la interfaz de terminal de TrinaxAI, aceleradas en los tramos de espera. Haz clic en cualquier clip para ver el video MP4 en calidad completa. Los modelos locales pequeños pueden equivocarse; consulta los [límites conocidos](#límites-conocidos).</sub>

**También incluye:**

- **[Modelos locales a la medida de tu equipo](#modelos-y-hardware)**: la configuración detecta CPU, memoria, GPU y VRAM y elige un perfil `8gb`, `16gb`, `32gb`, `64gb` o `128gb`. El perfil `8gb` funciona solo con CPU.
- **Enrutamiento por tipo de tarea**: chat local con Ollama y enrutamiento para chat, código, razonamiento y matemáticas.
- **RAG híbrido**: búsqueda sobre código y documentos con citas, colecciones e indexación incremental.
- **Investigación profunda**: `trinaxai research "..." --depth 2`; añade `--web` para apoyarla en búsqueda web.
- **Búsqueda web, memoria, voz y visión**: todo opcional.
- **Interfaz de terminal a pantalla completa y CLI**: `trinaxai` abre la TUI de Textual (`--classic` mantiene el REPL por líneas) para chat, agente, indexación, investigación, diagnósticos y exportaciones desde cualquier directorio.
- **Una PWA instalable**: HTTPS, para escritorio y móvil, con modo llamada y emparejamiento por scopes.
- **Español e inglés**: el instalador, la CLI y la app.
- **Comprobaciones de salud**: `trinaxai doctor` y `trinaxai status` revisan la instalación y sus servicios.

---

## Modelos y hardware

La configuración elige un perfil según la memoria y los recursos gráficos:

| Perfil | Chat | Código (agente) | Respuestas rápidas | Embeddings |
| --- | --- | --- | --- | --- |
| `8gb` | `qwen3.5:2b` | `qwen3.5:2b` | `qwen3.5:2b` | `qwen3-embedding:0.6b` |
| `16gb` | `gemma4:e4b` | `gemma4:e4b` | `qwen3.5:2b` | `qwen3-embedding:4b` |
| `32gb` | `gemma4:26b` | `qwen3.8:27b` | `gemma4:e4b` | `qwen3-embedding:8b` |
| `64gb` | `qwen4:35b-a3b` | `flint-1.1:40b-a2b` | `gemma4:e4b` | `qwen3-embedding:8b` |
| `128gb` | `qwen3.8:27b-q8_0` | `flint-1.1:40b-a2b` | `gemma4:26b` | `qwen3-embedding:8b` |

El perfil `8gb` funciona solo con CPU. Consulta la
[referencia de configuración](docs/CONFIGURATION.es.md) para modelos y recursos.
Consulta la [evaluación de modelos](docs/MODEL_EVALUATION.es.md) y los [benchmarks de modelos](docs/MODEL_BENCHMARK.es.md) para ver el arnés de evaluación y los resultados medidos.

---

## Instalar

Usa el paquete npm en Linux, macOS o Windows. Necesitas Node.js 22 o posterior
con npm disponible en la terminal.

~~~bash
npm install -g trinaxai@latest
trinaxai setup
~~~

El lanzador descarga el release oficial correspondiente, verifica su checksum
SHA-256 e inicia la configuración de la plataforma. El flujo prepara el
backend, la PWA, Ollama y los modelos recomendados.

La instalación empieza con una bienvenida y te pregunta el idioma (español o
inglés). Luego comprueba el espacio en disco y la conexión, te hace todas las
preguntas opcionales al principio (descargar modelos, iniciar ahora,
autoarranque, comprobación semanal de actualizaciones, acceso desde otros
dispositivos) y muestra un plan de
instalación para que lo confirmes antes de cambiar nada. Ejecuta `trinaxai setup`
de nuevo sobre una instalación existente para repararla, actualizarla o
desinstalarla.

El lanzador npm es la única ruta de instalación pública para usuarios finales.
Los scripts de plataforma del repositorio implementan el release por debajo;
no necesitas descargarlos ni ejecutarlos directamente.

### Opciones de configuración

| Necesidad | Comando |
| --- | --- |
| Aplazar modelos | `trinaxai setup --no-models` |
| Preparar sin iniciar servicios | `trinaxai setup --no-start` |
| Permitir que otros dispositivos de tu red abran TrinaxAI (por defecto: solo este equipo) | `trinaxai setup --lan-access` |
| Elegir un perfil | `trinaxai setup --profile 16gb` |
| Previsualizar cambios | `trinaxai setup --dry-run` |
| Omitir la pregunta de idioma | `trinaxai setup --language es` |
| Automatizar | `trinaxai setup --yes` (o `--non-interactive`) |

Consulta [configuración](docs/CONFIGURATION.es.md) para ajustar modelos, límites
o proveedores.

### Empezar a usar TrinaxAI

Ejecuta primero la comprobación de salud:

~~~bash
trinaxai doctor
trinaxai status
~~~

Después abre [https://localhost:3334](https://localhost:3334). El navegador
puede pedirte que confíes en el certificado local la primera vez.

Haz una pregunta sobre los archivos indexados:

~~~bash
trinaxai ask "Resume mi proyecto indexado" --engine rag
~~~

Si aplazaste la descarga de modelos, ejecuta `trinaxai setup` cuando estés
listo. Usa `trinaxai --help` para consultar todos los comandos.

### Comandos diarios

Usa la CLI desde cualquier directorio después de la instalación:

| Objetivo | Comando |
| --- | --- |
| Abrir el asistente interactivo | `trinaxai chat` |
| Hacer una pregunta | `trinaxai ask "..." --engine rag` |
| Indexar una carpeta | `trinaxai index ./documentos` |
| Ejecutar investigación (añade `--web` para apoyarla en búsqueda web) | `trinaxai research "..." --depth 2` |
| Usar el agente | `trinaxai agent --workspace .` |
| Revisar servicios | `trinaxai status` |
| Ver o cambiar quién puede abrir TrinaxAI | `trinaxai network` / `trinaxai network off` |
| Iniciar o detener servicios | `trinaxai start` / `trinaxai stop` |
| Diagnosticar | `trinaxai doctor --strict` |
| Actualizar | `trinaxai update` |
| Eliminar TrinaxAI | `trinaxai uninstall` |

---

## Límites conocidos

- Preguntas sobre código respondidas por modelos locales pequeños: las fuentes
  citadas a veces son erróneas o incompletas, así que abre el archivo citado
  antes de fiarte de una respuesta.
- `trinaxai research` es lento en un equipo sin GPU.
- No medido: el flujo completo (instalación, chat, RAG, agente y app web) en
  Windows, con GPU y con modelos grandes. macOS y Windows están cubiertos por las
  comprobaciones automáticas de CI, no por ejecuciones de extremo a extremo.

## Privacidad y seguridad

TrinaxAI enlaza los servicios locales a loopback por defecto. Ollama no se
expone como proxy genérico. Los navegadores LAN deben emparejarse con un código
de un solo uso y reciben únicamente las capacidades que concedas, dispositivo por
dispositivo. Puedes permitir que un dispositivo concreto indexe, use el Agente o
modifique datos; el apagado, la gestión de modelos, el emparejamiento de
dispositivos, el restablecimiento de fábrica y la autoaprobación del Agente
(YOLO) siempre siguen siendo solo del host.

Mantén privados los puertos `3333` y `11434`, protege `storage/.proxy_secret` y
usa una VPN en vez de exponer el host a Internet. Lee la
[guía de seguridad](docs/SECURITY.es.md) y la [guía de pairing LAN](docs/NETWORK_PAIRING.es.md)
antes de conectar otro dispositivo.

---

## Documentación

| Quieres… | Consulta |
| --- | --- |
| Instalar, actualizar o eliminar | [Centro de documentación](docs/README.es.md) |
| Configurar modelos, RAG, red o límites | [Configuración](docs/CONFIGURATION.es.md) |
| Consultar una variable de entorno | [Variables de entorno](docs/ENVIRONMENT_VARIABLES.es.md) |
| Usar todos los comandos | [Referencia CLI](docs/CLI_REFERENCE.es.md) |
| Entender la arquitectura | [Arquitectura](docs/ARCHITECTURE.es.md) |
| Integrar la API HTTP | [Referencia de API](docs/API_REFERENCE.es.md) |
| Resolver un error | [Solución de problemas](docs/TROUBLESHOOTING.es.md) |
| Emparejar otro dispositivo | [Pairing LAN](docs/NETWORK_PAIRING.es.md) |
| Desarrollar o contribuir | [Guía del desarrollador](docs/DEVELOPER_GUIDE.es.md) |

La PWA también expone estas guías en **Configuración → Documentación**.

## Comunidad y soporte

- **Preguntas e ideas:** [GitHub Discussions](https://github.com/TrinaxCode/TrinaxAI/discussions).
- **Errores y propuestas de funciones:** [abre un issue](https://github.com/TrinaxCode/TrinaxAI/issues). Ejecuta antes `trinaxai doctor --strict` y lee la [guía de soporte](docs/SUPPORT.es.md).
- **Informes de seguridad:** sigue la [política de seguridad](docs/SECURITY.es.md).
- **Sigue el proyecto:** [dale una estrella al repositorio](https://github.com/TrinaxCode/TrinaxAI) y consulta los [cambios](docs/CHANGELOG.es.md) y los [releases](https://github.com/TrinaxCode/TrinaxAI/releases).

## Desarrollo

Esta sección es para contribuidores que trabajan desde un checkout. Los
usuarios finales deben usar la instalación npm anterior.

~~~bash
git clone https://github.com/TrinaxCode/TrinaxAI.git
cd TrinaxAI
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock
(cd chat-pwa && npm ci && npm run dev)
~~~

Ejecuta `make check` antes de enviar cambios. Consulta la
[guía para contribuir](docs/CONTRIBUTING.es.md) para el flujo completo.

## Licencia

TrinaxAI se distribuye bajo AGPL-3.0-or-later. Consulta [LICENSE](LICENSE) y
la [guía de marca](docs/TRADEMARK.es.md).

Creado por [TrinaxCode](https://github.com/TrinaxCode)
