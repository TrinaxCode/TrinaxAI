#!/usr/bin/env bash
# TrinaxAI — One-Command Installer (Linux/macOS/Windows Bash)
# Linux/macOS release-pinned install (this script is copied into each stable release):
#   version="2.0.0"
#   base="https://github.com/TrinaxCode/TrinaxAI/releases/download/v${version}"
#   installer="$(mktemp)"; manifest="$(mktemp)"
#   curl --fail --location --output "$installer" "${base}/TrinaxAI-${version}-installer.sh"
#   curl --fail --location --output "$manifest" "${base}/SHA256SUMS"
#   expected="$(awk -v asset="TrinaxAI-${version}-installer.sh" '$2 == asset || $2 == "*" asset { print $1; exit }' "$manifest")"
#   if command -v sha256sum >/dev/null 2>&1; then actual="$(sha256sum "$installer" | awk '{print $1}')"; elif command -v shasum >/dev/null 2>&1; then actual="$(shasum -a 256 "$installer" | awk '{print $1}')"; else echo "A SHA-256 tool (sha256sum or shasum) is required." >&2; exit 2; fi
#   if [ -z "$expected" ] || [ "$actual" != "$expected" ]; then echo "Installer SHA-256 verification failed." >&2; exit 1; fi
#   bash -n "$installer" && bash "$installer"
# The SHA-256 check is mandatory; detached GPG verification is optional only
# with a signing-key fingerprint obtained independently (same-release keys are
# not an authenticity anchor; use the pinned public key in docs/RELEASE_SIGNING.md).

set -euo pipefail

SCRIPT_DIR=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi

LANGUAGE="${TRINAXAI_LANG:-${LANG:-en}}"
LANGUAGE_EXPLICIT="${TRINAXAI_LANG:-}"
LANGUAGE_LOWER="$(printf '%s' "$LANGUAGE" | tr '[:upper:]' '[:lower:]')"
case "$LANGUAGE_LOWER" in es*|*_es*) LANGUAGE=es ;; *) LANGUAGE=en ;; esac
language_prev=""
for language_arg in "$@"; do
  language_value=""
  case "$language_arg" in
    --language=*|--lang=*) language_value="${language_arg#*=}" ;;
    *) case "$language_prev" in --language|--lang) language_value="$language_arg" ;; esac ;;
  esac
  if [ -n "$language_value" ]; then
    LANGUAGE_EXPLICIT="$language_value"
    LANGUAGE_LOWER="$(printf '%s' "$language_value" | tr '[:upper:]' '[:lower:]')"
    case "$LANGUAGE_LOWER" in es*) LANGUAGE=es ;; *) LANGUAGE=en ;; esac
  fi
  language_prev="$language_arg"
done
ARG_NONINTERACTIVE=0
ARG_HELP=0
for argument in "$@"; do
  case "$argument" in --non-interactive|--yes|-y|--dry-run) ARG_NONINTERACTIVE=1;; esac
  case "$argument" in --help|-h) ARG_HELP=1;; esac
done
if [ "$ARG_HELP" != "1" ] && [ -z "$LANGUAGE_EXPLICIT" ] && [ "${TRINAXAI_NONINTERACTIVE:-0}" != "1" ] && [ "$ARG_NONINTERACTIVE" != "1" ] && [ "${TRINAXAI_DRY_RUN:-0}" != "1" ] && [ -r /dev/tty ]; then
  read -r -p "Select language / Selecciona idioma [en/es, default: $LANGUAGE]: " language_reply </dev/tty || language_reply=""
  case "$(printf '%s' "$language_reply" | tr '[:upper:]' '[:lower:]')" in es*) LANGUAGE=es ;; en*) LANGUAGE=en ;; esac
  LANGUAGE_EXPLICIT=prompt
fi
tr_text_es() {
    case "$1" in
      title) echo 'Instalador de TrinaxAI en un comando' ;;
      'TrinaxAI - Local AI Assistant') echo 'TrinaxAI - Asistente de IA local' ;;
      'TrinaxAI is ready!') echo 'TrinaxAI está listo' ;;
      'Installation prepared; TrinaxAI is not running.') echo 'Instalación preparada; TrinaxAI no está en ejecución.' ;;
      usage) echo 'Uso' ;;
      guided) echo 'Instalación guiada (pregunta opciones)' ;;
      automatic) echo 'Instalación automática para CI/scripts' ;;
      skip_models) echo 'Omitir descargas; requiere los modelos configurados ya instalados' ;;
      help) echo 'Mostrar esta ayuda' ;;
      '--install-dir requires a path') echo 'Se requiere una ruta para --install-dir' ;;
      'Unknown option:'*) echo "Opción desconocida:${1#Unknown option:}" ;;
      'Privacy') echo 'Privacidad' ;;
      'Installing bubblewrap (sandbox for the Agent terminal tool)...') echo 'Instalando bubblewrap (sandbox para la terminal del Agente)...' ;;
      'bubblewrap available: the Agent terminal tool is sandboxed') echo 'bubblewrap disponible: la terminal del Agente se ejecuta aislada' ;;
      'bubblewrap is not installed: the Agent terminal tool stays disabled (file tools still work).') echo 'bubblewrap no está instalado: la terminal del Agente seguirá desactivada (las herramientas de archivos funcionan).' ;;
      "Install the 'bubblewrap' package with your package manager to enable it.") echo "Instala el paquete 'bubblewrap' con tu gestor de paquetes para activarla." ;;
      'Local-first; web search and downloads use the network') echo 'Prioridad local; la búsqueda web y las descargas usan Internet' ;;
      'Repository ready at '*) echo "Repositorio listo en${1#Repository ready at}" ;;
      'Setup mode: Normal recommended or Advanced manual? [N/a]') echo 'Modo de instalación: Normal recomendado o Avanzado manual? [N/a]' ;;
      'Choose profile [default: '*) echo "Elige el perfil [por defecto: ${1#Choose profile [default: }" ;;
      'Use recommended Ollama models, or configure your own? [R/o]') echo '¿Usar los modelos de Ollama recomendados o configurar los tuyos? [R/o]' ;;
      'Model pull failed:') echo 'Falló la descarga del modelo:' ;;
      'Preflight checks') echo 'Comprobaciones previas' ;;
      'Free disk space: '*) echo "Espacio libre en disco: ${1#Free disk space: }" ;;
      'Not enough free disk space at '*) echo "No hay espacio libre suficiente en el disco: ${1#Not enough free disk space at }" ;;
      'At least 3GB are needed for the application; models need 6GB to 50GB more depending on your profile.') echo 'Se necesitan al menos 3 GB para la aplicación; los modelos necesitan entre 6 y 50 GB más según tu perfil.' ;;
      'Free some space or choose another location with --install-dir PATH.') echo 'Libera espacio o elige otra ubicación con --install-dir RUTA.' ;;
      'Internet connection to GitHub works') echo 'La conexión a Internet con GitHub funciona' ;;
      'Cannot reach github.com. Check your internet connection or proxy settings and run the installer again.') echo 'No se puede conectar con github.com. Revisa tu conexión a Internet o tu proxy y ejecuta el instalador de nuevo.' ;;
      'Cannot reach github.com; continuing because the source is already on this computer.') echo 'No se puede conectar con github.com; se continúa porque el código ya está en este equipo.' ;;
      'Your choices') echo 'Tus elecciones' ;;
      'Answer a few questions now; the rest of the installation runs on its own.') echo 'Responde unas preguntas ahora; el resto de la instalación se hace sola.' ;;
      'Models are large (several GB); your hardware profile decides which ones.') echo 'Los modelos son grandes (varios GB); tu perfil de hardware decide cuáles.' ;;
      'Check for TrinaxAI updates every week? It only checks; it never installs anything without you.') echo '¿Comprobar cada semana si hay actualizaciones de TrinaxAI? Solo comprueba; nunca instala nada sin ti.' ;;
      'Installation plan') echo 'Plan de instalación' ;;
      'Location') echo 'Ubicación' ;;
      'Language') echo 'Idioma' ;;
      'Download models now') echo 'Descargar modelos ahora' ;;
      'Start TrinaxAI when finished') echo 'Iniciar TrinaxAI al terminar' ;;
      'Start with your computer') echo 'Iniciar con tu equipo' ;;
      'Weekly update check') echo 'Comprobación semanal de actualizaciones' ;;
      'Install voice (speech-to-text, call mode)') echo 'Instalar voz (dictado y modo llamada)' ;;
      'Voice dependencies installed (speech-to-text and call mode)') echo 'Dependencias de voz instaladas (dictado y modo llamada)' ;;
      'Voice dependencies could not be installed; text chat still works. Retry with: trinaxai update (trinaxai doctor shows the voice status)') echo 'No se pudieron instalar las dependencias de voz; el chat de texto sigue funcionando. Reintenta con: trinaxai update (trinaxai doctor muestra el estado de la voz)' ;;
      'Voice dependencies skipped (--no-voice). Add them later with: TRINAXAI_INSTALL_VOICE=1 trinaxai update') echo 'Dependencias de voz omitidas (--no-voice). Añádelas más tarde con: TRINAXAI_INSTALL_VOICE=1 trinaxai update' ;;
      'requirements-voice.lock not found; voice dependencies were not installed') echo 'No se encontró requirements-voice.lock; no se instalaron las dependencias de voz' ;;
      'Allow other devices on your home or local network to open TrinaxAI? Each device must be paired with a one-time code. Choose N to keep TrinaxAI on this computer only.') echo '¿Permitir que otros dispositivos de tu red doméstica o local abran TrinaxAI? Cada dispositivo debe emparejarse con un código de un solo uso. Elige N para usar TrinaxAI solo en este equipo.' ;;
      'Host administration always stays on this computer, whatever you choose.') echo 'La administración del equipo siempre queda en este equipo, elijas lo que elijas.' ;;
      'Access from other devices') echo 'Acceso desde otros dispositivos' ;;
      'This computer only. To allow other devices later, run: trinaxai network refresh') echo 'Solo este equipo. Para permitir otros dispositivos más tarde, ejecuta: trinaxai network refresh' ;;
      'Other devices: trust the certificate (trinaxai network), then pair with a one-time code from Settings > Advanced.') echo 'Otros dispositivos: confía en el certificado (trinaxai network) y empareja con un código de un solo uso desde Configuración > Avanzado.' ;;
      'Yes') echo 'Sí' ;;
      'No') echo 'No' ;;
      'Continue with this installation?') echo '¿Continuar con esta instalación?' ;;
      'Cancelled. Nothing was changed.') echo 'Cancelado. No se cambió nada.' ;;
      'It is safe to run the installer again; it resumes and keeps your data and settings.') echo 'Puedes ejecutar el instalador de nuevo sin riesgo; continúa donde quedó y conserva tus datos y configuración.' ;;
      'Check your setup with: trinaxai doctor') echo 'Comprueba tu instalación con: trinaxai doctor' ;;
      'Detected RAM') echo 'RAM detectada' ;;
      'Recommended profile') echo 'Perfil recomendado' ;;
      '  1) 8gb     About 8GB RAM') echo '  1) 8gb     Aproximadamente 8 GB de RAM' ;;
      '  2) 16gb    About 16GB RAM') echo '  2) 16gb    Aproximadamente 16 GB de RAM' ;;
      '  3) 32gb    About 32GB RAM or capable GPU') echo '  3) 32gb    Aproximadamente 32 GB o GPU capaz' ;;
      '  4) 64gb    64GB+ RAM or powerful GPU') echo '  4) 64gb    64 GB+ de RAM o GPU potente' ;;
      'Model roles TrinaxAI needs:') echo 'Roles de modelos que necesita TrinaxAI:' ;;
      '  General chat: conversation and everyday questions') echo '  Chat general: conversación y preguntas cotidianas' ;;
      '  Code/deep:    code, reasoning, refactors, project analysis') echo '  Código/profundo: código, razonamiento, refactors y análisis de proyectos' ;;
      '  Embeddings:   RAG indexing and semantic search') echo '  Embeddings: indexación RAG y búsqueda semántica' ;;
      '  Vision:       image and screenshot analysis') echo '  Visión: análisis de imágenes y capturas de pantalla' ;;
      'Deprecated LAN system option ignored; host administration stays localhost-only.') echo 'La opción obsoleta de sistema por LAN se ignora; la administración del host queda solo en localhost.' ;;
      'Open TrinaxAI at') echo 'Enlaces de acceso' ;;
      'Localhost') echo 'Localhost' ;;
      'LAN / Red local') echo 'LAN' ;;
      'RAG health') echo 'Salud de RAG' ;;
      'Ollama API') echo 'API de Ollama' ;;
      'Quick start') echo 'Inicio rápido' ;;
      'CLI') echo 'CLI' ;;
      'New terminal') echo 'Terminal nueva' ;;
      'Open one if your current shell cannot find the new CLI yet') echo 'Abre una si tu shell actual todavía no encuentra la nueva CLI' ;;
      'Shutdown') echo 'Apagado' ;;
      'System test') echo 'Prueba del sistema' ;;
      'Updates') echo 'Actualizaciones' ;;
      'Automatic check every week') echo 'Comprobación automática semanal' ;;
      'Docs') echo 'Documentación' ;;
      'Same WiFi network required. Check firewall: ports 3333, 3334') echo 'Se requiere la misma red WiFi. Comprueba el firewall: puertos 3333 y 3334' ;;
      'LAN system control remains localhost-only') echo 'El control del sistema por LAN queda restringido a localhost' ;;
      'Star the repo') echo 'Dale una estrella al repositorio' ;;
      '100% open source - AGPL-3.0-or-later') echo '100% código abierto - AGPL-3.0-or-later' ;;
      'DRY-RUN: nothing will be downloaded, installed, or changed.') echo 'SIMULACIÓN: no se descargará, instalará ni modificará nada.' ;;
      '0/6 Repository') echo '0/6 Repositorio' ;;
      '1/6 System Dependencies') echo '1/6 Dependencias del sistema' ;;
      '1.5/6 TrinaxAI Profile') echo '1.5/6 Perfil de TrinaxAI' ;;
      '2/6 Ollama (Local AI Engine)') echo '2/6 Ollama (motor de IA local)' ;;
      '3/6 Python Virtual Environment') echo '3/6 Entorno virtual de Python' ;;
      '4/6 PWA Frontend') echo '4/6 Frontend PWA' ;;
      '5/6 AI Models') echo '5/6 Modelos de IA' ;;
      '6/6 Auto-Start on Boot') echo '6/6 Inicio automático' ;;
      'Would use repository directory:'*) echo "Se usaría el directorio del repositorio:${1#Would use repository directory:}" ;;
      'Source package download simulated') echo 'Descarga del paquete fuente simulada' ;;
      'Would check/install Python 3.10+, Node.js 22+, npm, curl, unzip, and OpenSSL') echo 'Se comprobarían/instalarían Python 3.10+, Node.js 22+, npm, curl, unzip y OpenSSL' ;;
      'Python, Node.js, and system dependency checks simulated') echo 'Comprobaciones de Python, Node.js y dependencias simuladas' ;;
      'Would detect RAM, select a hardware profile, and write .env') echo 'Se detectaría la RAM, se elegiría un perfil de hardware y se escribiría .env' ;;
      'Profile and configuration generation simulated') echo 'Generación de perfil y configuración simulada' ;;
      'Would check Ollama, start it if needed, and verify http://localhost:11434/api/tags') echo 'Se comprobaría Ollama, se iniciaría si hace falta y se verificaría http://localhost:11434/api/tags' ;;
      'Would use the official Ollama installer if ollama is unavailable') echo 'Se usaría el instalador oficial de Ollama si Ollama no está disponible' ;;
      'Ollama availability and fallback checks simulated') echo 'Comprobaciones de Ollama y fallback simuladas' ;;
      'Would create/update .venv and install Python dependencies') echo 'Se crearía/actualizaría .venv y se instalarían las dependencias Python' ;;
      'Python environment changes simulated') echo 'Cambios del entorno Python simulados' ;;
      'Would run npm ci and npm run build') echo 'Se ejecutarían npm ci y npm run build' ;;
      'PWA build simulated') echo 'Compilación de la PWA simulada' ;;
      'Would check Ollama and pull configured models') echo 'Se comprobaría Ollama y se descargarían los modelos configurados' ;;
      'Model checks and downloads simulated') echo 'Comprobaciones y descargas de modelos simuladas' ;;
      'Would optionally start TrinaxAI and configure auto-start/weekly updates') echo 'Se iniciaría TrinaxAI opcionalmente y se configurarían el inicio automático y las actualizaciones semanales' ;;
      'Service and auto-start changes simulated') echo 'Cambios de servicio e inicio automático simulados' ;;
      'Dry-run finished; no changes were made') echo 'Simulación terminada; no se hicieron cambios' ;;
      'CLI PATH saved in '*) echo "PATH de la CLI guardado en ${1#CLI PATH saved in }" ;;
      'Administrator access is required for:'*) echo "Se requieren permisos de administrador para:${1#Administrator access is required for:}" ;;
      'Install the system dependencies manually, then run this installer again.') echo 'Instala las dependencias del sistema manualmente y vuelve a ejecutar este instalador.' ;;
      'Starting Ollama locally...') echo 'Iniciando Ollama localmente...' ;;
      'HTTPS certificate found') echo 'Certificado HTTPS encontrado' ;;
      'LAN IP changed to '*'; renewing the HTTPS certificate...') echo "La IP LAN cambió a ${1#LAN IP changed to }; renovando el certificado HTTPS..." ;;
      'OpenSSL was not found. HTTPS certificate generation skipped.') echo 'No se encontró OpenSSL. Se omitió la generación del certificado HTTPS.' ;;
      'The PWA may run as HTTP or show a browser security warning.') echo 'La PWA puede ejecutarse por HTTP o mostrar una advertencia de seguridad del navegador.' ;;
      'Creating local HTTPS certificate for TrinaxAI...') echo 'Creando certificado HTTPS local para TrinaxAI...' ;;
      'mkcert could not generate HTTPS certificate; trying OpenSSL.') echo 'mkcert no pudo generar el certificado HTTPS; se probará OpenSSL.' ;;
      'Could not generate HTTPS certificate.') echo 'No se pudo generar el certificado HTTPS.' ;;
      'HTTPS certificate generated') echo 'Certificado HTTPS generado' ;;
      'HTTPS certificate trusted in macOS login keychain') echo 'Certificado HTTPS confiado en el llavero de inicio de sesión de macOS' ;;
      'Could not auto-trust the certificate. Add '*) echo "No se pudo confiar automáticamente en el certificado. Añade${1#Could not auto-trust the certificate. Add}" ;;
      'Could not auto-trust the certificate. Import '*) echo "No se pudo confiar automáticamente en el certificado. Importa${1#Could not auto-trust the certificate. Import}" ;;
      'Could not auto-trust the certificate.'*) echo "No se pudo confiar automáticamente en el certificado.${1#Could not auto-trust the certificate.}" ;;
      'HTTPS certificate trusted in system CA store') echo 'Certificado HTTPS confiado en el almacén de CA del sistema' ;;
      'No supported CA trust updater found. Import '*) echo "No se encontró un actualizador de confianza CA compatible. Importa${1#No supported CA trust updater found. Import}" ;;
      'No supported CA trust updater found.'*) echo "No se encontró un actualizador de confianza CA compatible.${1#No supported CA trust updater found.}" ;;
      'Installing packages (Python, Node.js, npm, curl, unzip)...') echo 'Instalando paquetes (Python, Node.js, npm, curl, unzip)...' ;;
      'Distro packages did not provide Node.js 22+; downloading the official archive...') echo 'Los paquetes de la distribución no proporcionaron Node.js 22+; se descargará el archivo oficial...' ;;
      'Node.js 22+ installed from a SHA-256-verified archive') echo 'Node.js 22+ instalado desde un archivo verificado con SHA-256' ;;
      'npm was not installed. Node.js may be missing or installed from NodeSource.') echo 'npm no se instaló. Puede faltar Node.js o estar instalado desde NodeSource.' ;;
      'npm was not installed.'*) echo "npm no se instaló.${1#npm was not installed.}" ;;
      Install\ Node.js\ 22+\ with\ npm\ from\ *) echo "Instala Node.js 22+ con npm desde ${1#Install Node.js 22+ with npm from }" ;;
      'Unknown Linux package manager. Install Python 3.10+, pip, venv, Node.js 22+, npm, curl, unzip manually.') echo 'Gestor de paquetes de Linux desconocido. Instala manualmente Python 3.10+, pip, venv, Node.js 22+, npm y curl, unzip.' ;;
      'Unknown Linux package manager.'*) echo "Gestor de paquetes de Linux desconocido.${1#Unknown Linux package manager.}" ;;
      'Installation directory must be an absolute path:'*) echo "El directorio de instalación debe ser una ruta absoluta:${1#Installation directory must be an absolute path:}" ;;
      'Linux dependencies ready') echo 'Dependencias de Linux listas' ;;
      'Installing Homebrew...') echo 'Instalando Homebrew...' ;;
      'macOS dependencies ready') echo 'Dependencias de macOS listas' ;;
      'Windows detected. Please ensure you have:') echo 'Windows detectado. Asegúrate de tener:' ;;
      'Python 3.10 or newer was not found.') echo 'No se encontró Python 3.10 o posterior.' ;;
      'Node.js 22 or newer is required. Install an active Node.js LTS release and run the installer again.') echo 'Se requiere Node.js 22 o posterior. Instala una versión LTS activa de Node.js y vuelve a ejecutar el instalador.' ;;
      'Node.js 22 or newer is required.'*) echo "Se requiere Node.js 22 o posterior.${1#Node.js 22 or newer is required.}" ;;
      'npm was not found next to Node.js. Install the complete Node.js distribution and retry.') echo 'No se encontró npm junto a Node.js. Instala la distribución completa de Node.js y vuelve a intentarlo.' ;;
      'npm was not found next to Node.js.'*) echo "No se encontró npm junto a Node.js.${1#npm was not found next to Node.js.}" ;;
      'Runtime versions ready:'*) echo "Versiones del entorno listas:${1#Runtime versions ready:}" ;;
      'Unknown TRINAXAI_PROFILE='*) profile_value="${1#Unknown TRINAXAI_PROFILE=}"; echo "TRINAXAI_PROFILE desconocido=${profile_value%%; using *}; se usará ${profile_value#*; using }" ;;
      'Automatic setup selected: profile='*) echo "Configuración automática seleccionada: perfil=${1#Automatic setup selected: profile=}" ;;
      'Could not generate admin token.'*) echo "No se pudo generar el token de administrador.${1#Could not generate admin token.}" ;;
      'Admin token generated and saved to .env') echo 'Token de administrador generado y guardado en .env' ;;
      '.env written with profile='*) echo ".env escrito con el perfil ${1#.env written with profile=}" ;;
      'Ollama already installed') echo 'Ollama ya está instalado' ;;
      'Installing Ollama...') echo 'Instalando Ollama...' ;;
      'Download Ollama from:'*) echo "Descarga Ollama desde:${1#Download Ollama from:}" ;;
      'Install Ollama, then re-run this script for full setup.') echo 'Instala Ollama y vuelve a ejecutar este script para completar la configuración.' ;;
      'Continuing with Python and frontend setup...') echo 'Continuando con la configuración de Python y frontend...' ;;
      'Ollama installed') echo 'Ollama instalado' ;;
      'Could not create Python virtual environment.') echo 'No se pudo crear el entorno virtual de Python.' ;;
      'Install Python 3.10+ with venv support, then rerun ./install.sh') echo 'Instala Python 3.10+ con soporte venv y vuelve a ejecutar ./install.sh' ;;
      'Virtual environment exists but activation script was not found.') echo 'Existe el entorno virtual, pero no se encontró su script de activación.' ;;
      'Locked Python packages installed') echo 'Paquetes Python bloqueados instalados' ;;
      'Python packages installed') echo 'Paquetes Python instalados' ;;
      'requirements.txt not found - skipping') echo 'No se encontró requirements.txt; se omite' ;;
      'TrinaxAI CLI installed in editable mode') echo 'CLI de TrinaxAI instalada en modo editable' ;;
      'CLI command linked:'*) echo "Comando CLI enlazado:${1#CLI command linked:}" ;;
      'CLI entry point was not found at '*) echo "No se encontró el punto de entrada de la CLI en ${1#CLI entry point was not found at }" ;;
      'PWA build failed - you can retry with:'*) echo "Falló la compilación de la PWA; puedes reintentarlo con:${1#PWA build failed - you can retry with:}" ;;
      'PWA dependencies installed') echo 'Dependencias de la PWA instaladas' ;;
      'Using dedicated npm cache:'*) echo "Usando caché de npm dedicado:${1#Using dedicated npm cache:}" ;;
      'Configured npm cache is a symbolic link; using a temporary cache.') echo 'El caché de npm configurado es un enlace simbólico; se usará un caché temporal.' ;;
      'The configured npm cache could not be used; retrying with a clean temporary cache.') echo 'No se pudo usar el caché de npm configurado; se reintentará con un caché temporal limpio.' ;;
      'Could not create a writable npm cache; retrying with a clean temporary cache.') echo 'No se pudo crear un caché de npm escribible; se reintentará con un caché temporal limpio.' ;;
      'Could not create a temporary npm cache.') echo 'No se pudo crear un caché temporal de npm.' ;;
      Node.js\ not\ found.\ Install\ from\ *) echo "No se encontró Node.js. Instálalo desde ${1#Node.js not found. Install from }" ;;
      'The PWA needs Node.js 22+ to build and serve') echo 'La PWA necesita Node.js 22+ para compilarse y servirse' ;;
      'chat-pwa/ directory not found') echo 'No se encontró el directorio chat-pwa/' ;;
      Only\ *GB\ free.*) disk_value="${1#Only }"; echo "Solo quedan ${disk_value%% free.*} libres. Las descargas de modelos pueden fallar; libera espacio antes de descargar modelos grandes." ;;
      Vision\ model\ *\ will\ download\ on\ first\ image\ analysis.) vision_value="${1#Vision model }"; echo "El modelo de visión ${vision_value%% will download on first image analysis.} se descargará al analizar la primera imagen." ;;
      'Ollama is not available yet; skipping model downloads.'*) echo "Ollama aún no está disponible; se omiten las descargas de modelos. TrinaxAI se instalará de todos modos." ;;
      'After installing/starting Ollama, run:'*) echo "Después de instalar/iniciar Ollama, ejecuta:${1#After installing/starting Ollama, run:}" ;;
      'Skipping model download.'*) echo "Se omite la descarga de modelos. Puedes descargarlos después con:${1#Skipping model download.}" ;;
      'Skipping model downloads; model preparation is deferred.') echo 'Se omite la descarga de modelos; la preparación queda para después.' ;;
      'Model downloads deferred; run the installer again when you are ready.') echo 'Las descargas de modelos quedan pendientes; vuelve a ejecutar el instalador cuando estés listo.' ;;
      'Starting TrinaxAI services...') echo 'Iniciando servicios de TrinaxAI...' ;;
      'Supervisor returned a non-zero status; checking the RAG API directly.') echo 'El supervisor devolvió un estado distinto de cero; se comprobará la API RAG directamente.' ;;
      'TrinaxAI and the RAG API are ready') echo 'TrinaxAI y la API RAG están listas' ;;
      'Backend, PWA, and smoke inference are ready') echo 'Backend, PWA e inferencia de prueba están listas' ;;
      'TrinaxAI did not answer on the health endpoint yet.'*) echo "TrinaxAI aún no responde en el endpoint de salud.${1#TrinaxAI did not answer on the health endpoint yet.}" ;;
      'Start skipped. Run '*) echo "Inicio omitido. Ejecuta${1#Start skipped. Run}" ;;
      'Start skipped.'*) echo "Inicio omitido.${1#Start skipped.}" ;;
      'Enabling safe weekly updates from GitHub...') echo 'Activando actualizaciones semanales seguras desde GitHub...' ;;
      'Automatic updates enabled (weekly)') echo 'Actualizaciones automáticas activadas (semanales)' ;;
      'Could not enable the weekly task. Run: '*) echo "No se pudo activar la tarea semanal. Ejecuta:${1#Could not enable the weekly task. Run:}" ;;
      'Could not enable the weekly task.'*) echo "No se pudo activar la tarea semanal.${1#Could not enable the weekly task.}" ;;
      'Auto-start enabled') echo 'Inicio automático activado' ;;
      'Could not enable auto-start automatically. Use: '*) echo "No se pudo activar el inicio automático. Usa:${1#Could not enable auto-start automatically. Use:}" ;;
      'Could not enable auto-start automatically.'*) echo "No se pudo activar el inicio automático.${1#Could not enable auto-start automatically.}" ;;
      'Auto-start skipped because TrinaxAI was not started. Enable it after starting TrinaxAI.') echo 'El inicio automático se omitió porque TrinaxAI no se inició. Actívalo después de iniciar TrinaxAI.' ;;
      'Auto-start skipped. Enable it later in PWA Settings.') echo 'Inicio automático omitido. Actívalo después en Configuración de la PWA.' ;;
      'Auto-start skipped.'*) echo "Inicio automático omitido.${1#Auto-start skipped.}" ;;
      '--profile requires a value') echo 'Se requiere un valor para --profile' ;;
      '--language requires a value') echo 'Se requiere un valor para --language' ;;
      'No interactive terminal; using default answer for:'*) echo "No hay una terminal interactiva; se usará la respuesta predeterminada para:${1#No interactive terminal; using default answer for:}" ;;
      'Setup mode: Normal recommended or Advanced manual?') echo 'Modo de configuración: ¿Normal recomendado o Avanzado manual?' ;;
      'Choose profile') echo 'Elige el perfil' ;;
      'General chat model') echo 'Modelo de chat general' ;;
      'Code model') echo 'Modelo de código' ;;
      'Deep analysis model') echo 'Modelo de análisis profundo' ;;
      'Fast model') echo 'Modelo rápido' ;;
      'Embedding model for RAG') echo 'Modelo de embeddings para RAG' ;;
      'Vision/image model') echo 'Modelo de visión/imágenes' ;;
      'Required Ollama model is not ready:'*) echo "El modelo requerido de Ollama no está listo:${1#Required Ollama model is not ready:}" ;;
      'TrinaxAI backend is not ready on port '*) echo "El backend de TrinaxAI no está listo en el puerto${1#TrinaxAI backend is not ready on port }" ;;
      'TrinaxAI PWA is not ready on port '*) echo "La PWA de TrinaxAI no está lista en el puerto${1#TrinaxAI PWA is not ready on port }" ;;
      'TrinaxAI smoke inference failed.') echo 'Falló la inferencia de prueba de TrinaxAI.' ;;
      'No official Node.js 22 binary is available for Linux architecture:'*) echo "No hay un binario oficial de Node.js 22 para la arquitectura Linux:${1#No official Node.js 22 binary is available for Linux architecture:}" ;;
      'Could not resolve a current Node.js 22 release from nodejs.org.') echo 'No se pudo determinar una versión actual de Node.js 22 desde nodejs.org.' ;;
      'nodejs.org returned an invalid Node.js version:'*) echo "nodejs.org devolvió una versión de Node.js no válida:${1#nodejs.org returned an invalid Node.js version:}" ;;
      'Node.js 22 checksum manifest has no valid entry for '*) echo "El manifiesto de sumas de Node.js 22 no tiene una entrada válida para${1#Node.js 22 checksum manifest has no valid entry for }" ;;
      'sha256sum, shasum, or openssl is required to verify Node.js.') echo 'Se requiere sha256sum, shasum u openssl para verificar Node.js.' ;;
      'The Node.js archive failed SHA-256 verification.') echo 'El archivo de Node.js no superó la verificación SHA-256.' ;;
      'The Node.js archive was incomplete.') echo 'El archivo de Node.js estaba incompleto.' ;;
      'System dependencies already available') echo 'Las dependencias del sistema ya están disponibles' ;;
      'Homebrew is required but was not found. Install Homebrew and run the installer again.') echo 'Se requiere Homebrew, pero no se encontró. Instala Homebrew y vuelve a ejecutar el instalador.' ;;
      'macOS dependencies could not be installed.') echo 'No se pudieron instalar las dependencias de macOS.' ;;
      'Homebrew is not writable by your user.') echo 'Tu usuario no tiene permiso de escritura en Homebrew.' ;;
      'Run this command in Terminal, then run the installer again:') echo 'Ejecuta este comando en Terminal y luego vuelve a ejecutar el instalador:' ;;
      '  • Python 3.10+ from '*) echo "  • Python 3.10+ desde${1#  • Python 3.10+ from }" ;;
      '  • WSL2 recommended for full functionality') echo '  • Se recomienda WSL2 para disfrutar de toda la funcionalidad' ;;
      'Installer failed with exit code '*'. The error is above.') echo "El instalador falló con el código de salida ${1#Installer failed with exit code }; el error aparece arriba." ;;
      'Press Enter to close this window...') echo 'Presiona Enter para cerrar esta ventana...' ;;
      'Refusing an unsafe installation directory:'*) echo "Se rechaza un directorio de instalación inseguro:${1#Refusing an unsafe installation directory:}" ;;
      'Installation directory must not be a symbolic link:'*) echo "El directorio de instalación no puede ser un enlace simbólico:${1#Installation directory must not be a symbolic link:}" ;;
      'Installation directory is not a directory:'*) echo "El directorio de instalación no es un directorio:${1#Installation directory is not a directory:}" ;;
      'Downloaded source package is empty.') echo 'El paquete fuente descargado está vacío.' ;;
      'Downloaded source package is not a valid gzip-compressed tar archive.') echo 'El paquete fuente descargado no es un archivo tar comprimido con gzip válido.' ;;
      'Downloaded source package contains duplicate paths.') echo 'El paquete fuente descargado contiene rutas duplicadas.' ;;
      'Downloaded source package contains an unsafe path:'*) echo "El paquete fuente descargado contiene una ruta insegura:${1#Downloaded source package contains an unsafe path:}" ;;
      'Downloaded source package must contain one source directory.') echo 'El paquete fuente descargado debe contener un solo directorio fuente.' ;;
      'Downloaded source package contains runtime data:'*) echo "El paquete fuente descargado contiene datos de ejecución:${1#Downloaded source package contains runtime data:}" ;;
      'Downloaded source package has an unexpected root directory.') echo 'El paquete fuente descargado tiene un directorio raíz inesperado.' ;;
      'Downloaded source package is missing pyproject.toml.') echo 'Al paquete fuente descargado le falta pyproject.toml.' ;;
      'Downloaded source package metadata could not be inspected.') echo 'No se pudieron inspeccionar los metadatos del paquete fuente descargado.' ;;
      'Downloaded source package contains an unsafe link or file type.') echo 'El paquete fuente descargado contiene un enlace o tipo de archivo inseguro.' ;;
      'Downloaded source package has no usable source directory.') echo 'El paquete fuente descargado no tiene un directorio fuente utilizable.' ;;
      '0/6 Downloading TrinaxAI') echo '0/6 Descargando TrinaxAI' ;;
      'Install directory exists but is not a TrinaxAI installation:'*) echo "El directorio de instalación existe, pero no es una instalación de TrinaxAI:${1#Install directory exists but is not a TrinaxAI installation:}" ;;
      'Choose another location with --install-dir PATH.') echo 'Elige otra ubicación con --install-dir PATH.' ;;
      'The existing installation is version '*) rest="${1#The existing installation is version }"; echo "La instalación existente es la versión ${rest%%, not *}, no la ${rest#*, not }" ;;
      'Update it with ./update.sh inside that folder, or move that folder aside and run the installer again.') echo 'Actualízala con ./update.sh dentro de esa carpeta, o mueve esa carpeta a otro sitio y vuelve a ejecutar el instalador.' ;;
      'Existing TrinaxAI installation found at '*) echo "Se encontró una instalación existente de TrinaxAI en${1#Existing TrinaxAI installation found at }" ;;
      'TRINAXAI_RELEASE_VERSION must be a semantic version.') echo 'TRINAXAI_RELEASE_VERSION debe ser una versión semántica.' ;;
      'Source package URL must use HTTPS.') echo 'La URL del paquete fuente debe usar HTTPS.' ;;
      'TRINAXAI_SOURCE_URL requires TRINAXAI_SOURCE_SHA256.') echo 'TRINAXAI_SOURCE_URL requiere TRINAXAI_SOURCE_SHA256.' ;;
      'Could not obtain a valid SHA-256 for the source package.') echo 'No se pudo obtener un SHA-256 válido para el paquete fuente.' ;;
      'sha256sum or shasum is required to verify the source package.') echo 'Se requiere sha256sum o shasum para verificar el paquete fuente.' ;;
      'The source package failed SHA-256 verification.') echo 'El paquete fuente no superó la verificación SHA-256.' ;;
      'Could not detect hardware or calculate the recommended profile.') echo 'No se pudo detectar el hardware ni calcular el perfil recomendado.' ;;
      'Could not calculate model recommendations for profile='*) echo "No se pudieron calcular las recomendaciones de modelos para el perfil ${1#Could not calculate model recommendations for profile=}" ;;
      'Use recommended Ollama models, or configure your own?') echo '¿Usar los modelos recomendados de Ollama o configurar modelos propios?' ;;
      'Continue configuration generated for profile='*) echo "Configuración de Continue generada para el perfil ${1#Continue configuration generated for profile=}" ;;
      'Refusing to write .env through a symbolic link.') echo 'Se rechaza escribir .env a través de un enlace simbólico.' ;;
      '.env already exists; preserving the existing configuration') echo 'Ya existe .env; se conserva la configuración existente' ;;
      'Ollama is not ready on http://localhost:11434.') echo 'Ollama no está listo en http://localhost:11434.' ;;
      'Ollama is not installed. Download it from: '*) echo "Ollama no está instalado. Descárgalo desde:${1#Ollama is not installed. Download it from:}" ;;
      'Ollama API ready') echo 'API de Ollama lista' ;;
      'Ollama installation completed without a usable ollama command.') echo 'La instalación de Ollama terminó sin un comando ollama utilizable.' ;;
      'PWA dependency installation failed.') echo 'Falló la instalación de dependencias de la PWA.' ;;
      'PWA build failed - retry with:'*) echo "Falló la compilación de la PWA; reintenta con:${1#PWA build failed - retry with:}" ;;
      'PWA build completed without dist/index.html') echo 'La compilación de la PWA terminó sin dist/index.html' ;;
      'PWA build ready') echo 'Compilación de la PWA lista' ;;
      'Node.js 22+ and npm are required to build the PWA. Install them from '*) echo "Se necesitan Node.js 22+ y npm para compilar la PWA. Instálalos desde${1#Node.js 22+ and npm are required to build the PWA. Install them from }" ;;
      'chat-pwa/package.json and package-lock.json are required for the PWA.') echo 'La PWA requiere chat-pwa/package.json y package-lock.json.' ;;
      'TrinaxAI works best with these models:') echo 'TrinaxAI funciona mejor con estos modelos:' ;;
      'General chat:') echo 'Chat general:' ;;
      'Code/router:') echo 'Código/router:' ;;
      'Deep analysis:') echo 'Análisis profundo:' ;;
      'Embeddings:') echo 'Embeddings:' ;;
      'Vision (lazy):') echo 'Visión (bajo demanda):' ;;
      'Pulling') echo 'Descargando' ;;
      'Ollama is not available; required models cannot be prepared.') echo 'Ollama no está disponible; no se pueden preparar los modelos requeridos.' ;;
      'Required Ollama models are not ready. Re-run without --no-models or pull the configured models.') echo 'Los modelos requeridos de Ollama no están listos. Vuelve a ejecutar sin --no-models o descarga los modelos configurados.' ;;
      'Required Ollama models are not ready.'*) echo "Los modelos requeridos de Ollama no están listos.${1#Required Ollama models are not ready.}" ;;
      'Download the configured Ollama models now? Choose N to defer model downloads.') echo '¿Descargar ahora los modelos configurados de Ollama? Elige N para dejar las descargas para después.' ;;
      'Model pull failed:') echo 'Falló la descarga del modelo:' ;;
      'Start TrinaxAI now after install?') echo '¿Iniciar TrinaxAI después de instalar?' ;;
      'TrinaxAI services failed to start.') echo 'No se pudieron iniciar los servicios de TrinaxAI.' ;;
      'Start TrinaxAI automatically when your computer turns on?') echo '¿Iniciar TrinaxAI automáticamente al encender el equipo?' ;;
      'You can change this later in the PWA Settings page.') echo 'Puedes cambiar esto después en la página Configuración de la PWA.' ;;
      'Enable auto-start on boot?') echo '¿Activar el inicio automático al arrancar?' ;;
      'Settings, indexes, models, and personal data were preserved.') echo 'Se conservaron la configuración, los índices, los modelos y los datos personales.' ;;
      *) echo "$1" ;;
    esac
  }
tr_text_en() { case "$1" in title) echo 'TrinaxAI One-Command Installer' ;; usage) echo 'Usage:' ;; guided) echo 'Guided install (asks optional choices)' ;; automatic) echo 'Automatic install for CI/scripts' ;; skip_models) echo 'Skip model downloads; prepare them later' ;; help) echo 'Show this help' ;; 'LAN / Red local') echo 'LAN' ;; *) echo "$1" ;; esac; }
if [ "$LANGUAGE" = "es" ]; then
  tr_text() { tr_text_es "$@"; }
else
  tr_text() { tr_text_en "$@"; }
fi

RED='\033[0;31m'; GREEN='\033[0;32m'; BLUE='\033[0;34m'
YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'; BOLD='\033[1m'
# Plain text for logs, pipes and NO_COLOR (https://no-color.org), so captured output has no escape codes.
if [ -n "${NO_COLOR:-}" ] || [ ! -t 1 ]; then
  RED=''; GREEN=''; BLUE=''; YELLOW=''; CYAN=''; NC=''; BOLD=''
fi

usage() {
  if [ "$LANGUAGE" = "es" ]; then
    cat <<EOF
$(tr_text title)

$(tr_text usage):
  ./install.sh                 $(tr_text guided)
  ./install.sh --interactive   $(tr_text guided) (por defecto)
  ./install.sh --non-interactive  $(tr_text automatic)
  ./install.sh --no-models     $(tr_text skip_models)
  ./install.sh --no-vision     Flag de compatibilidad; visión se descarga al usarla
  ./install.sh --no-voice      No instalar la voz (dictado y modo llamada)
  ./install.sh --no-autostart  No activar el arranque automático
  ./install.sh --no-auto-update No activar la actualización semanal automática
  ./install.sh --no-start      No iniciar TrinaxAI después de instalar
  ./install.sh --lan-access    Permitir que otros dispositivos de la red local abran TrinaxAI
  ./install.sh --no-lan-access Usar TrinaxAI solo en este equipo
  ./install.sh --dry-run      Simular todos los pasos sin modificar el sistema
  ./install.sh --lan-system    Compatibilidad obsoleta; se ignora y el host sigue siendo solo localhost
  ./install.sh --profile 8gb|16gb|32gb|64gb|128gb
  ./install.sh --install-dir PATH  Elegir el directorio de aplicación
  ./install.sh --help          $(tr_text help)

Qué hace:
  1. Instala dependencias del sistema (Python, Node.js, npm, curl, unzip)
  2. Detecta CPU, RAM, GPU y VRAM; recomienda un perfil de hardware
  3. Escribe .env con la IP LAN detectada y la flota de modelos
  4. Instala Ollama si falta
  5. Crea el entorno virtual de Python e instala dependencias
  6. Construye el frontend PWA
  7. Pregunta si debe descargar modelos Ollama recomendados
  8. Pregunta si debe activar el arranque automático e iniciar TrinaxAI
  9. Activa una comprobación semanal segura de GitHub

Variables adicionales: TRINAXAI_PROFILE, TRINAXAI_INTERACTIVE, TRINAXAI_NONINTERACTIVE,
TRINAXAI_INSTALL_MODELS, TRINAXAI_INSTALL_VISION, TRINAXAI_INSTALL_VOICE, TRINAXAI_ENABLE_AUTOSTART,
TRINAXAI_ENABLE_AUTO_UPDATE, TRINAXAI_START_NOW, TRINAXAI_LAN_ACCESS, TRINAXAI_ALLOW_LAN_SYSTEM (obsoleta e ignorada),
TRINAXAI_ADMIN_TOKEN, TRINAXAI_HOME y TRINAXAI_LANG.
EOF
  else
    cat <<EOF
$(tr_text title)

$(tr_text usage):
  ./install.sh                 $(tr_text guided)
  ./install.sh --interactive   $(tr_text guided) (default)
  ./install.sh --non-interactive  $(tr_text automatic)
  ./install.sh --no-models     $(tr_text skip_models)
  ./install.sh --no-vision     Compatibility flag; vision downloads on first use
  ./install.sh --no-voice      Do not install voice (speech-to-text and call mode)
  ./install.sh --no-autostart  Do not enable boot autostart
  ./install.sh --no-auto-update Do not enable the weekly automatic update
  ./install.sh --no-start      Do not start TrinaxAI after install
  ./install.sh --lan-access    Let other devices on the local network open TrinaxAI
  ./install.sh --no-lan-access Use TrinaxAI on this computer only
  ./install.sh --dry-run      Simulate every step without changing the system
  ./install.sh --lan-system    Deprecated compatibility flag; ignored, host administration stays localhost-only
  ./install.sh --profile 8gb|16gb|32gb|64gb|128gb
  ./install.sh --install-dir PATH  Choose the application directory
  ./install.sh --help          $(tr_text help)

What it does:
  1. Installs system dependencies (Python, Node.js, npm, curl, unzip)
  2. Detects CPU, RAM, GPU and VRAM; recommends a hardware profile
  3. Writes .env with the detected LAN IP and model fleet
  4. Installs Ollama if missing
  5. Creates the Python virtual environment and installs dependencies
  6. Builds the PWA frontend
  7. Asks whether to pull recommended Ollama models
  8. Asks whether to enable boot autostart and start TrinaxAI
  9. Enables a safe weekly GitHub update check

Additional variables: TRINAXAI_PROFILE, TRINAXAI_INTERACTIVE, TRINAXAI_NONINTERACTIVE,
TRINAXAI_INSTALL_MODELS, TRINAXAI_INSTALL_VISION, TRINAXAI_INSTALL_VOICE, TRINAXAI_ENABLE_AUTOSTART,
TRINAXAI_ENABLE_AUTO_UPDATE, TRINAXAI_START_NOW, TRINAXAI_LAN_ACCESS, TRINAXAI_ALLOW_LAN_SYSTEM (deprecated and ignored),
TRINAXAI_ADMIN_TOKEN, TRINAXAI_HOME, TRINAXAI_NPM_CACHE and TRINAXAI_LANG.
EOF
  fi
  exit "${1:-0}"
}

INTERACTIVE="${TRINAXAI_INTERACTIVE:-1}"
NONINTERACTIVE="${TRINAXAI_NONINTERACTIVE:-0}"
if [ "$NONINTERACTIVE" = "1" ]; then
  INTERACTIVE=0
fi
INSTALL_MODELS="${TRINAXAI_INSTALL_MODELS:-1}"
INSTALL_VISION="${TRINAXAI_INSTALL_VISION:-1}"
# Empty means "not decided": keep the choice saved in .env, otherwise install voice.
INSTALL_VOICE="${TRINAXAI_INSTALL_VOICE:-}"
ENABLE_AUTOSTART="${TRINAXAI_ENABLE_AUTOSTART:-1}"
ENABLE_AUTO_UPDATE="${TRINAXAI_ENABLE_AUTO_UPDATE:-1}"
# Empty means "not decided": ask when interactive, otherwise keep this computer only.
case "$(printf '%s' "${TRINAXAI_LAN_ACCESS:-}" | tr '[:upper:]' '[:lower:]')" in
  1|true|yes|on) LAN_ACCESS=1 ;;
  0|false|no|off) LAN_ACCESS=0 ;;
  *) LAN_ACCESS="" ;;
esac
START_NOW="${TRINAXAI_START_NOW:-1}"
DRY_RUN="${TRINAXAI_DRY_RUN:-0}"
PROFILE_OVERRIDE="${TRINAXAI_PROFILE:-}"
LEGACY_LAN_SYSTEM_REQUEST=0
if [ "${TRINAXAI_ALLOW_LAN_SYSTEM:-0}" = "1" ]; then LEGACY_LAN_SYSTEM_REQUEST=1; fi
ENABLE_LAN_SYSTEM=0
ADMIN_TOKEN="${TRINAXAI_ADMIN_TOKEN:-}"
INSTALL_DIR="${TRINAXAI_HOME:-}"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --help|-h) usage;;
    --interactive) INTERACTIVE=1; NONINTERACTIVE=0;;
    --non-interactive|--yes|-y) INTERACTIVE=0; NONINTERACTIVE=1;;
    --no-models) INSTALL_MODELS=0; INSTALL_VISION=0;;
    --no-vision) INSTALL_VISION=0;;
    --no-voice) INSTALL_VOICE=0;;
    --no-autostart) ENABLE_AUTOSTART=0;;
    --no-auto-update) ENABLE_AUTO_UPDATE=0;;
    --no-start) START_NOW=0;;
    --lan-access) LAN_ACCESS=1;;
    --no-lan-access) LAN_ACCESS=0;;
    --dry-run) DRY_RUN=1; INTERACTIVE=0; NONINTERACTIVE=1; INSTALL_MODELS=1;;
    --lan-system) LEGACY_LAN_SYSTEM_REQUEST=1;;
    --profile)
      shift
      [ "$#" -gt 0 ] || { echo "$(tr_text '--profile requires a value')" >&2; exit 2; }
      PROFILE_OVERRIDE="${1:-}"
      ;;
    --profile=*)
      PROFILE_OVERRIDE="${1#*=}"
      [ -n "$PROFILE_OVERRIDE" ] || { echo "$(tr_text '--profile requires a value')" >&2; exit 2; }
      ;;
    --install-dir)
      shift
      INSTALL_DIR="${1:-}"
      [ -n "$INSTALL_DIR" ] || { echo "$(tr_text '--install-dir requires a path')" >&2; exit 2; }
      ;;
    --install-dir=*)
      INSTALL_DIR="${1#*=}"
      [ -n "$INSTALL_DIR" ] || { echo "$(tr_text '--install-dir requires a path')" >&2; exit 2; }
      ;;
    --language|--lang)
      shift
      [ "$#" -gt 0 ] || { echo "$(tr_text '--language requires a value')" >&2; exit 2; }
      LANGUAGE_EXPLICIT="${1:-}"
      LANGUAGE_LOWER="$(printf '%s' "$LANGUAGE_EXPLICIT" | tr '[:upper:]' '[:lower:]')"
      case "$LANGUAGE_LOWER" in es*|*_es*) LANGUAGE=es ;; *) LANGUAGE=en ;; esac
      ;;
    --language=*|--lang=*)
      LANGUAGE_EXPLICIT="${1#*=}"
      [ -n "$LANGUAGE_EXPLICIT" ] || { echo "$(tr_text '--language requires a value')" >&2; exit 2; }
      LANGUAGE_LOWER="$(printf '%s' "$LANGUAGE_EXPLICIT" | tr '[:upper:]' '[:lower:]')"
      case "$LANGUAGE_LOWER" in es*|*_es*) LANGUAGE=es ;; *) LANGUAGE=en ;; esac
      ;;
    *)
      echo "$(tr_text "Unknown option: $1")" >&2
      usage 2
      ;;
  esac
  shift
done

case "$PROFILE_OVERRIDE" in
  ""|8gb|16gb|32gb|64gb|128gb) ;;
  *) echo "Invalid --profile: $PROFILE_OVERRIDE (expected 8gb, 16gb, 32gb, 64gb, or 128gb)" >&2; exit 2;;
esac

if [ -z "$LANGUAGE_EXPLICIT" ] && [ "$INTERACTIVE" = "1" ] && [ -r /dev/tty ]; then
  language_reply=""
  read -r -p "Select language / Selecciona idioma [en/es, default: $LANGUAGE]: " language_reply </dev/tty || language_reply=""
  case "$(printf '%s' "$language_reply" | tr '[:upper:]' '[:lower:]')" in
  es|es-es|es_*) LANGUAGE=es ;;
    en|en-us|en_*) LANGUAGE=en ;;
  esac
fi
if [ "$LANGUAGE" = "es" ]; then
  tr_text() { tr_text_es "$@"; }
else
  tr_text() { tr_text_en "$@"; }
fi

print_header() { echo -e "\n${BLUE}${BOLD}=== $(tr_text "$1") ===${NC}\n"; }
print_ok()    { echo -e "  ${GREEN}[OK]${NC} $(tr_text "$1")"; }
print_warn()  { echo -e "  ${YELLOW}[!]${NC} $(tr_text "$1")"; }
print_err()   { echo -e "  ${RED}[X]${NC} $(tr_text "$1")"; }
print_info()  { echo -e "  ${CYAN}[i]${NC} $(tr_text "$1")"; }
ensure_cli_path() {
  case ":$PATH:" in
    *":$HOME/.local/bin:"*) return 0 ;;
  esac
  local profile line
  case "${SHELL:-}" in
    */fish)
      profile="$HOME/.config/fish/config.fish"
      line='fish_add_path "$HOME/.local/bin"'
      ;;
    */zsh)
      profile="$HOME/.zshrc"
      line='export PATH="$HOME/.local/bin:$PATH"'
      ;;
    */bash)
      if [ "${OS:-}" = "macos" ]; then profile="$HOME/.bash_profile"; else profile="$HOME/.bashrc"; fi
      line='export PATH="$HOME/.local/bin:$PATH"'
      ;;
    *)
      profile="$HOME/.profile"
      line='export PATH="$HOME/.local/bin:$PATH"'
      ;;
  esac
  mkdir -p "$(dirname "$profile")"
  if ! grep -Fq '# >>> TrinaxAI CLI >>>' "$profile" 2>/dev/null; then
    printf '\n%s\n%s\n%s\n' '# >>> TrinaxAI CLI >>>' "$line" '# <<< TrinaxAI CLI <<<' >> "$profile"
    print_ok "CLI PATH saved in $profile"
  fi
  PATH="$HOME/.local/bin:$PATH"
  export PATH
}
as_root() {
  if [ "$(id -u 2>/dev/null || echo 1)" = "0" ]; then
    "$@"
  elif command -v sudo >/dev/null 2>&1; then
    sudo "$@"
  else
    print_err "Administrator access is required for: $*"
    print_info "Install the system dependencies manually, then run this installer again."
    return 127
  fi
}
ask() {
  local prompt="$1" reply="" suffix=""
  if [[ "$prompt" == *" [Y/n]" ]]; then
    suffix=" [Y/n]"
    prompt="${prompt:0:${#prompt}-${#suffix}}"
  elif [[ "$prompt" == *" [y/N]" ]]; then
    suffix=" [y/N]"
    prompt="${prompt:0:${#prompt}-${#suffix}}"
  fi
  if [ "$LANGUAGE" = "es" ]; then
    case "$suffix" in
      " [Y/n]") suffix=" [S/n]" ;;
      " [y/N]") suffix=" [s/N]" ;;
    esac
  fi
  prompt="$(tr_text "$prompt")$suffix"
  if [ "${INTERACTIVE:-1}" != "1" ]; then
    echo ""
    return 0
  fi
  if [ -r /dev/tty ]; then
    read -r -p "$(echo -e "${GREEN}[?]${NC} $prompt ")" reply </dev/tty || reply=""
  elif [ -t 0 ]; then
    read -r -p "$(echo -e "${GREEN}[?]${NC} $prompt ")" reply || reply=""
  else
    echo -e "${YELLOW}[!]${NC} $(tr_text "No interactive terminal; using default answer for: $prompt")" >&2
  fi
  echo "$reply"
}
ask_default() {
  prompt="$1"
  default="$2"
  reply=$(ask "$prompt [$default]")
  if [ -z "$reply" ]; then
    echo "$default"
  else
    echo "$reply"
  fi
}
ask_yes_no() {
  local prompt="$1" default="${2:-y}" reply=""
  if [ "${INTERACTIVE:-1}" != "1" ]; then
    [[ "$default" =~ ^[Yy]$ ]]
    return $?
  fi
  if [[ "$default" =~ ^[Yy]$ ]]; then
    reply="$(ask "$prompt [Y/n]")"
    [[ "$reply" =~ ^[Nn] ]] && return 1
    return 0
  fi
  reply="$(ask "$prompt [y/N]")"
  [[ "$reply" =~ ^[Yy] ]] && return 0
  [ "$LANGUAGE" = "es" ] && [[ "$reply" =~ ^[Ss] ]] && return 0
  return 1
}

hardware_recommendations() {
  "$PYTHON_BIN" - "$1" <<'PY'
import sys

from trinaxai_core import EMBEDDING_DEFAULTS, VALID_PROFILES, detect_hardware, model_recommendations, select_profile

hardware = detect_hardware()
detected = select_profile(hardware)
requested = sys.argv[1].strip()
profile = requested if requested in VALID_PROFILES else detected
recommendations = model_recommendations(hardware, profile=profile)
large = profile in {"32gb", "64gb", "128gb"}
embed = recommendations["embed"]
embed_preset, embed_dims = EMBEDDING_DEFAULTS[embed]
embed_batch = "16" if profile == "64gb" else "8" if profile != "8gb" else "1"
embed_keep_alive = "30m" if large else "0s" if profile == "8gb" else "15m"
print("\t".join(
    [
        detected,
        str(round(float(hardware.get("ram", {}).get("total_bytes") or 0) / 1_000_000_000)),
        profile,
        recommendations["general"],
        recommendations["code"],
        recommendations["deep"],
        recommendations["fast"],
        embed_preset,
        embed,
        str(embed_dims),
        embed_batch,
        embed_keep_alive,
    ]
))
PY
}

# The address this computer uses to reach the local network (the default route),
# not the first interface: Docker, WSL and VPN adapters would otherwise win.
lan_ip() {
  local ip="" iface=""
  if [ "$OS" = "linux" ]; then
    ip="$(ip -4 route get 192.0.2.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") { print $(i + 1); exit }}')"
    [ -n "$ip" ] || ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
  elif [ "$OS" = "macos" ]; then
    iface="$(route -n get default 2>/dev/null | awk '/interface:/ {print $2; exit}')"
    [ -z "$iface" ] || ip="$(ipconfig getifaddr "$iface" 2>/dev/null || true)"
    [ -n "$ip" ] || ip="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
  fi
  echo "$ip"
}

# macOS answers `hostname` with `Mac.local` (or `Mac.lan`, `Mac.home`...). Only the
# first label is the host name; appending `.local` to the whole value produced
# `Mac.local.local`, which no device can resolve and the certificate never matched.
short_hostname() {
  local name
  name="$(hostname 2>/dev/null || true)"
  name="${name%%.*}"
  echo "${name:-trinaxai}"
}

free_disk_gb() {
  df -Pk . 2>/dev/null | awk 'NR==2 { printf "%.0f", $4/1024/1024 }' || echo "0"
}

free_disk_gb_at() {
  local target="$1"
  while [ -n "$target" ] && [ ! -d "$target" ] && [ "$target" != "/" ]; do target="$(dirname "$target")"; done
  df -Pk "${target:-/}" 2>/dev/null | awk 'NR==2 { printf "%.0f", $4/1024/1024 }' || echo "0"
}

yes_no_label() {
  if [ "$1" = "1" ]; then tr_text "Yes"; else tr_text "No"; fi
}

# Fail early, in the user's language, before anything is downloaded or changed.
preflight_checks() {
  local free need_download="$1"
  print_header "Preflight checks"
  free="$(free_disk_gb_at "$PLAN_DIR")"
  print_info "Free disk space: ${free:-0}GB"
  if [ "${free:-0}" -gt 0 ] && [ "$free" -lt 3 ]; then
    print_err "Not enough free disk space at $PLAN_DIR: ${free}GB"
    print_info "At least 3GB are needed for the application; models need 6GB to 50GB more depending on your profile."
    print_info "Free some space or choose another location with --install-dir PATH."
    return 1
  fi
  if command -v curl >/dev/null 2>&1; then
    if curl -sS -o /dev/null --connect-timeout 10 --max-time 20 https://github.com >/dev/null 2>&1; then
      print_ok "Internet connection to GitHub works"
    elif [ "$need_download" = "1" ]; then
      print_err "Cannot reach github.com. Check your internet connection or proxy settings and run the installer again."
      return 1
    else
      print_warn "Cannot reach github.com; continuing because the source is already on this computer."
    fi
  fi
}

# Ask every optional question up front so the long steps that follow need no attention.
PREFS_COLLECTED=0
collect_preferences() {
  [ "${INTERACTIVE:-1}" = "1" ] || return 0
  print_header "Your choices"
  print_info "Answer a few questions now; the rest of the installation runs on its own."
  if [ "$INSTALL_MODELS" = "1" ]; then
    print_info "Models are large (several GB); your hardware profile decides which ones."
    ask_yes_no "Download the configured Ollama models now? Choose N to defer model downloads." y || INSTALL_MODELS=0
  fi
  if [ "$START_NOW" = "1" ]; then
    ask_yes_no "Start TrinaxAI now after install?" y || START_NOW=0
  fi
  if [ "$START_NOW" = "1" ] && [ "$ENABLE_AUTOSTART" = "1" ]; then
    print_info "You can change this later in the PWA Settings page."
    ask_yes_no "Enable auto-start on boot?" y || ENABLE_AUTOSTART=0
  fi
  if [ "$ENABLE_AUTO_UPDATE" = "1" ]; then
    ask_yes_no "Check for TrinaxAI updates every week? It only checks; it never installs anything without you." y || ENABLE_AUTO_UPDATE=0
  fi
  if [ -z "$LAN_ACCESS" ]; then
    print_info "Host administration always stays on this computer, whatever you choose."
    local lan_default=n
    [ "$(env_file_value TRINAXAI_PWA_HOST)" = "0.0.0.0" ] && lan_default=y
    if ask_yes_no "Allow other devices on your home or local network to open TrinaxAI? Each device must be paired with a one-time code. Choose N to keep TrinaxAI on this computer only." "$lan_default"; then LAN_ACCESS=1; else LAN_ACCESS=0; fi
  fi
  PREFS_COLLECTED=1
}

print_plan() {
  local language_name="English"
  [ "$LANGUAGE" = "es" ] && language_name="Español"
  print_header "Installation plan"
  echo "  $(tr_text 'Location'): $PLAN_DIR"
  echo "  $(tr_text 'Language'): $language_name"
  echo "  $(tr_text 'Download models now'): $(yes_no_label "$INSTALL_MODELS")"
  echo "  $(tr_text 'Start TrinaxAI when finished'): $(yes_no_label "$START_NOW")"
  echo "  $(tr_text 'Start with your computer'): $(yes_no_label "$([ "$START_NOW" = "1" ] && echo "$ENABLE_AUTOSTART" || echo 0)")"
  echo "  $(tr_text 'Weekly update check'): $(yes_no_label "$ENABLE_AUTO_UPDATE")"
  echo "  $(tr_text 'Install voice (speech-to-text, call mode)'): $(yes_no_label "$INSTALL_VOICE")"
  echo "  $(tr_text 'Access from other devices'): $(yes_no_label "$([ "$LAN_ACCESS" = "1" ] && echo 1 || echo 0)")"
  echo ""
}

ensure_ollama_running() {
  command -v ollama >/dev/null 2>&1 || return 1
  if curl -fsS http://localhost:11434/api/tags >/dev/null 2>&1; then
    return 0
  fi
  mkdir -p "$SCRIPT_DIR/logs"
  print_info "Starting Ollama locally..."
  OLLAMA_HOST="${OLLAMA_HOST:-127.0.0.1}" nohup ollama serve > "$SCRIPT_DIR/logs/ollama.log" 2>&1 &
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    curl -fsS http://localhost:11434/api/tags >/dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}

env_file_value() {
  local key="$1"
  [ -f ".env" ] || return 0
  awk -F= -v key="$key" '$1 == key { sub(/^[^=]*=/, ""); gsub(/\r$/, ""); print; exit }' .env
}

# Set or add KEY=VALUE in .env without touching other lines (keeps mode 600).
set_env_file_value() {
  local key="$1" value="$2" tmp
  [ -f ".env" ] && [ ! -L ".env" ] || return 1
  tmp="$(mktemp "${SCRIPT_DIR:-.}/.env.tmp.XXXXXX")" || return 1
  if awk -F= -v key="$key" -v value="$value" '
      BEGIN { done = 0 }
      $1 == key { if (!done) { print key "=" value; done = 1 } next }
      { print }
      END { if (!done) print key "=" value }
    ' .env > "$tmp" && chmod 600 "$tmp" && mv -f -- "$tmp" .env; then
    return 0
  fi
  rm -f -- "$tmp"
  return 1
}

# Keep the allowed browser origins in step with this computer's name and address
# when .env already exists (reinstall, update): a stale list made the PWA ask for
# a "network refresh" on its first start.
merge_cors_origins() {
  local current merged origin scheme port
  current="$(env_file_value TRINAXAI_CORS_ORIGINS)"
  [ -n "$current" ] || return 0
  merged="$current"
  for origin in "$LAN_HOSTNAME.local" ${LAN_IP:+"$LAN_IP"}; do
    for scheme in https http; do
      for port in 3334 3335; do
        case ",$merged," in
          *",$scheme://$origin:$port,"*) ;;
          *) merged="$merged,$scheme://$origin:$port" ;;
        esac
      done
    done
  done
  [ "$merged" = "$current" ] || set_env_file_value TRINAXAI_CORS_ORIGINS "$merged" || true
}

add_unique_model() {
  local model="$1"
  [ -n "$model" ] || return 0
  case " ${MODELS[*]-} " in
    *" $model "*) ;;
    *) MODELS+=("$model");;
  esac
}

configured_models() {
  local models
  models="$("$PYTHON_BIN" -m trinaxai.model_profiles --env-file "$SCRIPT_DIR/.env")" || return 1
  MODELS=()
  while IFS= read -r model; do add_unique_model "${model%$'\r'}"; done <<< "$models"
}

ollama_model_installed() {
  local model="$1"
  ollama list 2>/dev/null | awk -v model="$model" 'NR > 1 && $1 == model { found=1 } END { exit(found ? 0 : 1) }'
}

verify_models() {
  local model
  for model in "${MODELS[@]}"; do
    if ! ollama_model_installed "$model"; then
      print_err "Required Ollama model is not ready: $model"
      return 1
    fi
  done
}

wait_for_local_url() {
  local url="$1"
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    if curl -kfsS --connect-timeout 2 --max-time 5 "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  return 1
}

smoke_inference() {
  local response
  response="$(curl -kfsS --connect-timeout 3 --max-time 300 \
    -H 'Content-Type: application/json' \
    -d '{"messages":[{"role":"user","content":"Reply with the single word OK."}],"stream":false,"mode":"model","think":false}' \
    "$RAG_BASE_URL/v1/chat/completions")" || return 1
  if ! printf '%s' "$response" | "$PYTHON_BIN" -c \
    'import json, sys; data = json.load(sys.stdin); content = data["choices"][0]["message"]["content"]; raise SystemExit(0 if isinstance(content, str) and content.strip() else 1)'; then
    return 1
  fi
}

assert_runtime_ready() {
  local rag_port pwa_port scheme rag_url="" pwa_url=""
  rag_port="${TRINAXAI_PORT:-$(env_file_value TRINAXAI_PORT)}"
  rag_port="${rag_port:-3333}"
  pwa_port="${TRINAXAI_PWA_PORT:-$(env_file_value TRINAXAI_PWA_PORT)}"
  pwa_port="${pwa_port:-3334}"
  for scheme in https http; do
    if wait_for_local_url "$scheme://127.0.0.1:$rag_port/health"; then
      rag_url="$scheme://127.0.0.1:$rag_port"
      break
    fi
  done
  [ -n "$rag_url" ] || { print_err "TrinaxAI backend is not ready on port $rag_port."; return 1; }
  for scheme in https http; do
    if wait_for_local_url "$scheme://127.0.0.1:$pwa_port/"; then
      pwa_url="$scheme://127.0.0.1:$pwa_port"
      break
    fi
  done
  [ -n "$pwa_url" ] || { print_err "TrinaxAI PWA is not ready on port $pwa_port."; return 1; }
  RAG_BASE_URL="$rag_url"
  if [ "${INSTALL_MODELS:-1}" = "1" ]; then
    if ! smoke_inference; then
      print_err "TrinaxAI smoke inference failed."
      return 1
    fi
    print_ok "Backend, PWA, and smoke inference are ready"
  else
    print_ok "Backend and PWA are ready (smoke inference skipped because --no-models was selected)"
  fi
}

# Subject Alternative Names of a certificate, one per line. `openssl x509 -ext`
# does not exist in the LibreSSL that ships with macOS, so read the text dump.
cert_san() {
  openssl x509 -in "$1" -noout -text 2>/dev/null | awk '/Subject Alternative Name/ {getline; print; exit}' | tr ',' '\n' | sed 's/^ *//'
}

# Trust the generated certificate for the current user. Browsers on macOS and
# Linux do not read the same store, so each platform needs its own step.
trust_https_certificate() {
  local cert_crt="$1" mkcert_ok="$2"
  if [ "$OS" = "macos" ]; then
    if [ "$mkcert_ok" = "1" ]; then
      # mkcert signs with its own CA; trusting that CA covers every certificate it issues later.
      mkcert -install >/dev/null 2>&1 && \
        print_ok "HTTPS certificate authority trusted in the macOS keychain" || \
        print_warn "Could not trust the mkcert authority. Run: mkcert -install"
    else
      # The user domain (no -d) needs only the login password; the admin domain demanded sudo and failed silently.
      security add-trusted-cert -r trustRoot -k "$HOME/Library/Keychains/login.keychain-db" "$cert_crt" >/dev/null 2>&1 && \
        print_ok "HTTPS certificate trusted in macOS login keychain" || \
        print_warn "Could not auto-trust the certificate. Run: security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db $cert_crt"
    fi
  elif [ "$OS" = "linux" ]; then
    if [ "$mkcert_ok" = "1" ]; then
      mkcert -install >/dev/null 2>&1 && print_ok "HTTPS certificate authority trusted (system and browsers)" || \
        print_warn "Could not trust the mkcert authority. Run: mkcert -install"
      return 0
    fi
    if command -v update-ca-certificates >/dev/null 2>&1; then
      as_root cp "$cert_crt" /usr/local/share/ca-certificates/trinaxai-local.crt >/dev/null 2>&1 && \
      as_root chmod 0644 /usr/local/share/ca-certificates/trinaxai-local.crt >/dev/null 2>&1 && \
      as_root update-ca-certificates >/dev/null 2>&1 && \
        print_ok "HTTPS certificate trusted in system CA store" || \
        print_warn "Could not auto-trust the certificate. Import $cert_crt manually in your browser/system."
    elif command -v update-ca-trust >/dev/null 2>&1; then
      as_root cp "$cert_crt" /etc/pki/ca-trust/source/anchors/trinaxai-local.crt >/dev/null 2>&1 && \
      as_root chmod 0644 /etc/pki/ca-trust/source/anchors/trinaxai-local.crt >/dev/null 2>&1 && \
      as_root update-ca-trust >/dev/null 2>&1 && \
        print_ok "HTTPS certificate trusted in system CA store" || \
        print_warn "Could not auto-trust the certificate. Import $cert_crt manually in your browser/system."
    else
      print_warn "No supported CA trust updater found. Import $cert_crt manually in your browser/system."
    fi
    # Chrome, Chromium and Edge read the per-user NSS database, not the system store.
    if command -v certutil >/dev/null 2>&1; then
      mkdir -p "$HOME/.pki/nssdb" 2>/dev/null || true
      [ -f "$HOME/.pki/nssdb/cert9.db" ] || certutil -d "sql:$HOME/.pki/nssdb" -N --empty-password >/dev/null 2>&1 || true
      certutil -d "sql:$HOME/.pki/nssdb" -D -n "TrinaxAI Local HTTPS" >/dev/null 2>&1 || true
      certutil -d "sql:$HOME/.pki/nssdb" -A -t "C,," -n "TrinaxAI Local HTTPS" -i "$cert_crt" >/dev/null 2>&1 && \
        print_ok "HTTPS certificate trusted in the Chrome/Chromium certificate database" || true
    else
      print_info "Chrome/Chromium on Linux use their own certificate store; install libnss3-tools (certutil) and rerun, or import $cert_crt in Settings > Privacy > Manage certificates."
    fi
  fi
}

ensure_https_certificate() {
  mkdir -p "$SCRIPT_DIR/chat-pwa/certs"
  cert_key="$SCRIPT_DIR/chat-pwa/certs/localhost-key.pem"
  cert_file="$SCRIPT_DIR/chat-pwa/certs/localhost.pem"
  cert_crt="$SCRIPT_DIR/chat-pwa/certs/trinaxai-local.crt"
  host_short="$(short_hostname)"
  local_dns="$host_short.local"
  if [ -f "$cert_key" ] && [ -f "$cert_file" ]; then
    if { [ -z "${LAN_IP:-}" ] || ! command -v openssl >/dev/null 2>&1 || \
      cert_san "$cert_file" | grep -Fqx "IP Address:$LAN_IP"; } && \
      { ! command -v openssl >/dev/null 2>&1 || \
      cert_san "$cert_file" | grep -Fqix "DNS:$local_dns"; }; then
      print_ok "HTTPS certificate found"
      return 0
    fi
    print_info "Network or host name changed; renewing the HTTPS certificate..."
  fi
  if ! command -v openssl >/dev/null 2>&1 && ! command -v mkcert >/dev/null 2>&1; then
    print_warn "OpenSSL was not found. HTTPS certificate generation skipped."
    print_warn "The PWA may run as HTTP or show a browser security warning."
    return 0
  fi
  print_info "Creating local HTTPS certificate for TrinaxAI..."
  san_entries="DNS:localhost,DNS:$host_short,DNS:$local_dns,IP:127.0.0.1,IP:::1"
  if [ -n "${LAN_IP:-}" ]; then
    san_entries="$san_entries,IP:$LAN_IP"
  fi
  mkcert_ok=0
  if command -v mkcert >/dev/null 2>&1; then
    mkcert_names=(localhost "$host_short" "$local_dns" 127.0.0.1 ::1)
    if [ -n "${LAN_IP:-}" ]; then
      mkcert_names+=("$LAN_IP")
    fi
    mkcert -cert-file "$cert_file" -key-file "$cert_key" \
      "${mkcert_names[@]}" >/dev/null 2>&1 && mkcert_ok=1 || {
        print_warn "mkcert could not generate HTTPS certificate; trying OpenSSL."
      }
  fi
  if [ "$mkcert_ok" -ne 1 ]; then
    # Safari and Chrome on macOS reject a server certificate without serverAuth, a SAN and
    # a lifetime of at most 825 days; the old command set only the SAN and lived 1825 days.
    command -v openssl >/dev/null 2>&1 || { print_warn "OpenSSL was not found. HTTPS certificate generation skipped."; return 0; }
    openssl req -x509 -newkey rsa:2048 -sha256 -days 825 -nodes \
      -keyout "$cert_key" \
      -out "$cert_file" \
      -subj "/CN=TrinaxAI Local HTTPS" \
      -addext "subjectAltName=$san_entries" \
      -addext "basicConstraints=critical,CA:FALSE" \
      -addext "keyUsage=critical,digitalSignature,keyEncipherment" \
      -addext "extendedKeyUsage=serverAuth" >/dev/null 2>&1 || {
        print_warn "Could not generate HTTPS certificate."
        return 0
      }
  fi
  cp "$cert_file" "$cert_crt"
  chmod 600 "$cert_key" 2>/dev/null || true
  print_ok "HTTPS certificate generated"
  trust_https_certificate "$cert_crt" "$mkcert_ok"
}

install_node_22_linux() (
  local node_arch node_version archive_name temp_dir node_dir expected actual entry
  case "$(uname -m)" in
    x86_64|amd64) node_arch=x64 ;;
    aarch64|arm64) node_arch=arm64 ;;
    armv7l|armv7) node_arch=armv7l ;;
    ppc64le) node_arch=ppc64le ;;
    s390x) node_arch=s390x ;;
    *) print_err "No official Node.js 22 binary is available for Linux architecture: $(uname -m)"; exit 1 ;;
  esac
  print_info "Distro packages did not provide Node.js 22+; downloading the official archive..."
  temp_dir="$(mktemp -d "${TMPDIR:-/tmp}/trinaxai-node.XXXXXX")"
  trap 'rm -rf -- "$temp_dir"' EXIT
  if ! node_version="$(
    curl -fsSL --retry 3 --connect-timeout 15 --max-time 60 https://nodejs.org/dist/index.json |
      python3 -c 'import json, sys
releases = json.load(sys.stdin)
for release in releases:
    version = release.get("version", "")
    if version.startswith("v22."):
        print(version)
        break
else:
    raise SystemExit("No Node.js 22 release was found")'
  )"; then
    print_err "Could not resolve a current Node.js 22 release from nodejs.org."
    exit 1
  fi
  if [[ ! "$node_version" =~ ^v22\.[0-9]+\.[0-9]+$ ]]; then
    print_err "nodejs.org returned an invalid Node.js version: $node_version"
    exit 1
  fi
  archive_name="node-${node_version}-linux-${node_arch}.tar.xz"
  curl -fsSL --retry 3 --connect-timeout 15 --max-time 300 \
    -o "$temp_dir/$archive_name" "https://nodejs.org/dist/$node_version/$archive_name"
  curl -fsSL --retry 3 --connect-timeout 15 --max-time 60 \
    -o "$temp_dir/SHASUMS256.txt" "https://nodejs.org/dist/$node_version/SHASUMS256.txt"
  expected="$(awk -v asset="$archive_name" '$2 == asset { print $1; exit }' "$temp_dir/SHASUMS256.txt")"
  if [[ ! "$expected" =~ ^[0-9a-fA-F]{64}$ ]]; then
    print_err "Node.js 22 checksum manifest has no valid entry for $archive_name"
    exit 1
  fi
  if command -v sha256sum >/dev/null 2>&1; then
    actual="$(sha256sum "$temp_dir/$archive_name" | awk '{print $1}')"
  elif command -v shasum >/dev/null 2>&1; then
    actual="$(shasum -a 256 "$temp_dir/$archive_name" | awk '{print $1}')"
  elif command -v openssl >/dev/null 2>&1; then
    actual="$(openssl dgst -sha256 "$temp_dir/$archive_name" | awk '{print $NF}')"
  else
    print_err "sha256sum, shasum, or openssl is required to verify Node.js."
    exit 2
  fi
  if [ "${actual,,}" != "${expected,,}" ]; then
    print_err "The Node.js archive failed SHA-256 verification."
    exit 1
  fi
  node_dir="/usr/local/lib/nodejs/node-${node_version}-linux-${node_arch}"
  as_root mkdir -p /usr/local/lib/nodejs
  as_root rm -rf -- "$node_dir"
  as_root tar --no-same-owner --no-same-permissions -xJf "$temp_dir/$archive_name" -C /usr/local/lib/nodejs
  [ -x "$node_dir/bin/node" ] || { print_err "The Node.js archive was incomplete."; exit 1; }
  for entry in node npm npx corepack; do
    [ -e "$node_dir/bin/$entry" ] || continue
    as_root ln -sfn "$node_dir/bin/$entry" "/usr/local/bin/$entry"
  done
  print_ok "Node.js 22+ installed from a SHA-256-verified archive"
)

install_linux_deps() {
  if command -v python3 >/dev/null 2>&1 &&
    python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 10))' 2>/dev/null &&
    python3 -m pip --version >/dev/null 2>&1 &&
    python3 -m venv --help >/dev/null 2>&1 &&
    command -v node >/dev/null 2>&1 &&
    node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 22 ? 0 : 1)' 2>/dev/null &&
    command -v npm >/dev/null 2>&1 && command -v curl >/dev/null 2>&1 &&
    command -v unzip >/dev/null 2>&1 && command -v openssl >/dev/null 2>&1; then
    print_ok "System dependencies already available"
    return 0
  fi
  print_info "Installing packages (Python, Node.js, npm, curl, unzip)..."
  if command -v apt-get >/dev/null 2>&1; then
    as_root apt-get update -qq
    # npm ships with NodeSource/Node.js, but the distro npm package may conflict.
    # Try nodejs + npm together; if that fails, install nodejs alone.
    as_root apt-get install -y python3 python3-pip python3-venv curl unzip ufw openssl
    if ! command -v node >/dev/null 2>&1 || ! node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 22 ? 0 : 1)' 2>/dev/null; then
      as_root apt-get install -y nodejs npm 2>/dev/null || as_root apt-get install -y nodejs || true
    fi
    if ! command -v npm >/dev/null 2>&1; then
      print_warn "npm was not installed. Node.js may be missing or installed from NodeSource."
      print_info "Install Node.js 22+ with npm from https://nodejs.org or use your package manager."
    fi
  elif command -v dnf >/dev/null 2>&1; then
    as_root dnf install -y python3 python3-pip nodejs npm curl unzip openssl
  elif command -v pacman >/dev/null 2>&1; then
    as_root pacman -Sy --needed --noconfirm python python-pip nodejs npm curl unzip openssl
  elif command -v zypper >/dev/null 2>&1; then
    as_root zypper --non-interactive install python3 python3-pip nodejs npm curl unzip openssl
  elif command -v apk >/dev/null 2>&1; then
    as_root apk add python3 py3-pip py3-virtualenv nodejs npm curl unzip openssl
  else
    print_warn "Unknown Linux package manager. Install Python 3.10+, pip, venv, Node.js 22+, npm, curl, unzip manually."
  fi
  if ! command -v node >/dev/null 2>&1 || ! node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 22 ? 0 : 1)' 2>/dev/null; then
    install_node_22_linux
    export PATH="/usr/local/bin:$PATH"
    hash -r 2>/dev/null || true
  fi
}

# The Agent's terminal tool runs commands inside a networkless bubblewrap
# sandbox and refuses to run without one. Installing it is best-effort: the
# rest of TrinaxAI works without it, and `trinaxai doctor` reports the gap.
ensure_bubblewrap() {
  command -v bwrap >/dev/null 2>&1 && return 0
  print_info "Installing bubblewrap (sandbox for the Agent terminal tool)..."
  if command -v apt-get >/dev/null 2>&1; then
    as_root apt-get install -y bubblewrap || true
  elif command -v dnf >/dev/null 2>&1; then
    as_root dnf install -y bubblewrap || true
  elif command -v pacman >/dev/null 2>&1; then
    as_root pacman -S --needed --noconfirm bubblewrap || true
  elif command -v zypper >/dev/null 2>&1; then
    as_root zypper --non-interactive install bubblewrap || true
  elif command -v apk >/dev/null 2>&1; then
    as_root apk add bubblewrap || true
  fi
  if command -v bwrap >/dev/null 2>&1; then
    print_ok "bubblewrap available: the Agent terminal tool is sandboxed"
  else
    print_warn "bubblewrap is not installed: the Agent terminal tool stays disabled (file tools still work)."
    print_info "Install the 'bubblewrap' package with your package manager to enable it."
  fi
}

OS="unknown"
case "$(uname -s)" in
  Linux*)  OS="linux";;
  Darwin*) OS="macos";;
  MINGW*|MSYS*|CYGWIN*) OS="windows";;
esac

pause_on_macos_failure() {
  local status=$?
  trap - EXIT
  if [ "$status" -ne 0 ] && [ "${INSTALL_STARTED:-0}" = "1" ]; then
    printf '\n[!] %s\n' "$(tr_text "Installer failed with exit code $status. The error is above.")" >&2
    printf '[i] %s\n' "$(tr_text 'It is safe to run the installer again; it resumes and keeps your data and settings.')" >&2
  fi
  if [ "$status" -ne 0 ] && [ "$OS" = "macos" ] && [ "${INTERACTIVE:-0}" = "1" ] && [ -r /dev/tty ]; then
    read -r -p "$(tr_text 'Press Enter to close this window...')" _ </dev/tty || true
  fi
  exit "$status"
}
trap pause_on_macos_failure EXIT

npm_cache_dir() {
  if [ -n "${TRINAXAI_NPM_CACHE:-}" ]; then
    printf '%s\n' "$TRINAXAI_NPM_CACHE"
  elif [ "$OS" = "macos" ]; then
    printf '%s\n' "${XDG_CACHE_HOME:-$HOME/Library/Caches}/TrinaxAI/npm"
  else
    printf '%s\n' "${XDG_CACHE_HOME:-$HOME/.cache}/TrinaxAI/npm"
  fi
}

run_npm_ci() {
  local cache_dir="${TRINAXAI_NPM_CACHE:-}" temp_cache="" status=0
  cache_dir="${cache_dir:-$(npm_cache_dir)}"

  if [ -L "$cache_dir" ]; then
    print_warn "Configured npm cache is a symbolic link; using a temporary cache."
  elif mkdir -p -- "$cache_dir" 2>/dev/null; then
    print_info "Using dedicated npm cache: $cache_dir"
    if npm --cache "$cache_dir" ci; then
      return 0
    fi
    print_warn "The configured npm cache could not be used; retrying with a clean temporary cache."
  else
    print_warn "Could not create a writable npm cache; retrying with a clean temporary cache."
  fi

  temp_cache="$(mktemp -d "${TMPDIR:-/tmp}/trinaxai-npm-cache.XXXXXX")" || {
    print_err "Could not create a temporary npm cache."
    return 1
  }
  if npm --cache "$temp_cache" ci; then
    rm -rf -- "$temp_cache"
    return 0
  else
    status=$?
  fi
  rm -rf -- "$temp_cache"
  return "$status"
}

validate_install_dir() {
  case "$INSTALL_DIR" in
    ""|/|.|..|../*|*/../*|*/..|*$'\n'*|*$'\r'*)
      print_err "Refusing an unsafe installation directory: $INSTALL_DIR"
      exit 2
      ;;
  esac
  case "$INSTALL_DIR" in
    /*) ;;
    *)
      print_err "Installation directory must be an absolute path: $INSTALL_DIR"
      exit 2
      ;;
  esac
  if [ -L "$INSTALL_DIR" ]; then
    print_err "Installation directory must not be a symbolic link: $INSTALL_DIR"
    exit 2
  fi
  if [ -e "$INSTALL_DIR" ] && [ ! -d "$INSTALL_DIR" ]; then
    print_err "Installation directory is not a directory: $INSTALL_DIR"
    exit 2
  fi
}

validate_source_archive() {
  local archive="$1" listing="$2" normalized_listing types entry root relative top line
  [ -s "$archive" ] || { print_err "Downloaded source package is empty."; return 1; }
  if ! LC_ALL=C tar -tzf "$archive" > "$listing" 2>/dev/null; then
    print_err "Downloaded source package is not a valid gzip-compressed tar archive."
    return 1
  fi
  normalized_listing="${listing}.normalized"
  sed 's:/$::' "$listing" > "$normalized_listing"
  if [ "$(sort "$normalized_listing" | uniq -d | head -n 1)" ]; then
    print_err "Downloaded source package contains duplicate paths."
    return 1
  fi

  root=""
  while IFS= read -r entry || [ -n "$entry" ]; do
    [ -n "$entry" ] || continue
    case "$entry" in
      *$'\r'*|*$'\t'*|/*|\\*|[A-Za-z]:*|../*|*/../*|*/..|..|*//*|./*|*/./*|*/.)
        print_err "Downloaded source package contains an unsafe path: $entry"
        return 1
        ;;
    esac
    top="${entry%%/*}"
    if [ -z "$root" ]; then
      root="$top"
    elif [ "$top" != "$root" ]; then
      print_err "Downloaded source package must contain one source directory."
      return 1
    fi
    if [ "$entry" != "$root" ]; then
      relative="${entry#"$root"/}"
      case "$relative" in
        .env|.env/*|.venv|.venv/*|backups|backups/*|local_sources|local_sources/*|logs|logs/*|storage|storage/*|chat-pwa/certs|chat-pwa/certs/*)
          print_err "Downloaded source package contains runtime data: $entry"
          return 1
          ;;
      esac
    fi
  done < "$normalized_listing"

  case "$root" in TrinaxAI-*) ;; *) print_err "Downloaded source package has an unexpected root directory."; return 1;; esac
  if ! grep -Fqx "$root/pyproject.toml" "$normalized_listing"; then
    print_err "Downloaded source package is missing pyproject.toml."
    return 1
  fi
  types="${listing}.types"
  if ! LC_ALL=C tar -tvzf "$archive" > "$types" 2>/dev/null; then
    print_err "Downloaded source package metadata could not be inspected."
    return 1
  fi
  while IFS= read -r line || [ -n "$line" ]; do
    case "${line:0:1}" in
      d|-) ;;
      *) print_err "Downloaded source package contains an unsafe link or file type."; return 1;;
    esac
  done < "$types"
  SOURCE_ARCHIVE_ROOT="$root"
}

extract_source_archive() {
  local archive="$1" destination="$2" tar_options=()
  validate_source_archive "$archive" "${archive}.listing"
  mkdir -p "$destination"
  if tar --no-same-owner -tzf "$archive" >/dev/null 2>&1; then
    tar_options+=(--no-same-owner)
  fi
  if tar --no-same-permissions -tzf "$archive" >/dev/null 2>&1; then
    tar_options+=(--no-same-permissions)
  fi
  LC_ALL=C tar "${tar_options[@]}" -xzf "$archive" -C "$destination"
  [ -d "$destination/$SOURCE_ARCHIVE_ROOT" ] || {
    print_err "Downloaded source package has no usable source directory."
    return 1
  }
}

run_dry_run() {
  echo ""
  echo -e "${YELLOW}${BOLD}$(tr_text 'DRY-RUN: nothing will be downloaded, installed, or changed.')${NC}"
  echo ""
  print_plan
  print_header "0/6 Repository"
  print_info "Would use repository directory: $PLAN_DIR"
  print_ok "Source package download simulated"
  print_header "1/6 System Dependencies"
  print_info "Would check/install Python 3.10+, Node.js 22+, npm, curl, unzip, and OpenSSL"
  print_ok "Python, Node.js, and system dependency checks simulated"
  print_header "1.5/6 TrinaxAI Profile"
  print_info "Would select profile: ${PROFILE_OVERRIDE:-auto-detected}; would write .env"
  print_ok "Profile and configuration generation simulated"
  print_header "2/6 Ollama (Local AI Engine)"
  print_info "Would check Ollama, start it if needed, and verify http://localhost:11434/api/tags"
  print_info "Would use the official Ollama installer if ollama is unavailable"
  print_ok "Ollama availability and fallback checks simulated"
  print_header "3/6 Python Virtual Environment"
  print_info "Would create/update .venv and install Python dependencies"
  print_ok "Python environment changes simulated"
  print_header "4/6 PWA Frontend"
  print_info "Would run npm ci and npm run build"
  print_ok "PWA build simulated"
  print_header "5/6 AI Models"
  print_info "Would check Ollama and pull configured models"
  print_ok "Model checks and downloads simulated"
  print_header "6/6 Auto-Start on Boot"
  print_info "Would optionally start TrinaxAI and configure auto-start/weekly updates"
  print_ok "Service and auto-start changes simulated"
  echo ""
  echo -e "${BOLD}${CYAN}$(tr_text 'Open TrinaxAI at')${NC}"
  echo "  Localhost:       https://localhost:3334"
  if [ "$LAN_ACCESS" != "1" ]; then
    # Matches the real install: unless the user allowed it, nothing listens beyond this computer.
    echo "  $(tr_text 'LAN / Red local'): $(tr_text 'This computer only. To allow other devices later, run: trinaxai network refresh')"
  elif [ "$LANGUAGE" = "es" ]; then
    echo "  LAN / Red local: https://[TU-IP-LAN]:3334"
  else
    echo "  LAN:             https://[YOUR-LAN-IP]:3334"
  fi
  echo "  $(tr_text 'RAG health'): https://localhost:3333/health"
  echo ""
  print_ok "Dry-run finished; no changes were made"
  return 0
}

if [ -z "$INSTALL_DIR" ]; then
  if [ -f "$HOME/trinaxai/rag_api.py" ]; then
    INSTALL_DIR="$HOME/trinaxai"
  elif [ "$OS" = "macos" ]; then
    INSTALL_DIR="$HOME/Library/Application Support/TrinaxAI"
  else
    INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/trinaxai"
  fi
fi
validate_install_dir

# Where the application will live, and whether the source still has to be downloaded.
NEEDS_SOURCE_DOWNLOAD=1
PLAN_DIR="$INSTALL_DIR"
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/rag_api.py" ] && [ -f "$SCRIPT_DIR/pyproject.toml" ]; then
  NEEDS_SOURCE_DOWNLOAD=0
  PLAN_DIR="$SCRIPT_DIR"
elif [ -f "$INSTALL_DIR/rag_api.py" ] && [ -f "$INSTALL_DIR/pyproject.toml" ]; then
  NEEDS_SOURCE_DOWNLOAD=0
fi

# A reinstall or repair keeps the voice choice saved by the first installation.
if [ -z "$INSTALL_VOICE" ] && [ -f "$PLAN_DIR/.env" ] && [ ! -L "$PLAN_DIR/.env" ]; then
  INSTALL_VOICE="$(awk -F= '$1 == "TRINAXAI_INSTALL_VOICE" { sub(/^[^=]*=/, ""); gsub(/\r$/, ""); print; exit }' "$PLAN_DIR/.env" 2>/dev/null || true)"
fi
[ "$INSTALL_VOICE" = "0" ] || INSTALL_VOICE=1

if [ "$DRY_RUN" = "1" ]; then
  run_dry_run
  exit 0
fi

if [ "$OS" = "windows" ] && [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/install.ps1" ] && command -v powershell.exe >/dev/null 2>&1; then
  PS_ARGS=("-ExecutionPolicy" "Bypass" "-File" "$(cygpath -w "$SCRIPT_DIR/install.ps1" 2>/dev/null || printf '%s' "$SCRIPT_DIR/install.ps1")")
  [ "$INTERACTIVE" = "1" ] && PS_ARGS+=("-Interactive")
  [ "$NONINTERACTIVE" = "1" ] && PS_ARGS+=("-NonInteractive")
  [ "$INSTALL_MODELS" = "1" ] || PS_ARGS+=("-NoModels")
  [ "$INSTALL_VISION" = "1" ] || PS_ARGS+=("-NoVision")
  [ "$INSTALL_VOICE" = "1" ] || PS_ARGS+=("-NoVoice")
  [ "$ENABLE_AUTOSTART" = "1" ] || PS_ARGS+=("-NoAutostart")
  [ "$ENABLE_AUTO_UPDATE" = "1" ] || PS_ARGS+=("-NoAutoUpdate")
  [ "$START_NOW" = "1" ] || PS_ARGS+=("-NoStart")
  [ "$LAN_ACCESS" = "1" ] && PS_ARGS+=("-LanAccess")
  [ "$LAN_ACCESS" = "0" ] && PS_ARGS+=("-NoLanAccess")
  [ -z "$PROFILE_OVERRIDE" ] || PS_ARGS+=("-Profile" "$PROFILE_OVERRIDE")
  [ -z "$LANGUAGE_EXPLICIT" ] || PS_ARGS+=("-Language" "$LANGUAGE")
  [ -z "$INSTALL_DIR" ] || PS_ARGS+=("-InstallDir" "$INSTALL_DIR")
  exec powershell.exe "${PS_ARGS[@]}"
fi

echo ""
echo -e "${BLUE}${BOLD}$(tr_text 'TrinaxAI - Local AI Assistant')${NC}"
echo -e "${BLUE}${BOLD}github.com/TrinaxCode/TrinaxAI${NC}"
echo -e "  ${CYAN}OS:${NC} ${GREEN}${OS}${NC}"
echo -e "  ${CYAN}$(tr_text 'Privacy'):${NC} $(tr_text 'Local-first; web search and downloads use the network')"
echo ""

preflight_checks "$NEEDS_SOURCE_DOWNLOAD" || exit 1
collect_preferences
print_plan
if [ "$INTERACTIVE" = "1" ] && ! ask_yes_no "Continue with this installation?" y; then
  print_info "Cancelled. Nothing was changed."
  exit 0
fi

INSTALL_STARTED=1

# Download the source package when running from a piped script.
REPO_DIR="$INSTALL_DIR"
MANAGED_INSTALL=0
if [ -z "$SCRIPT_DIR" ] || [ ! -f "$SCRIPT_DIR/rag_api.py" ] || [ ! -f "$SCRIPT_DIR/pyproject.toml" ]; then
  print_header "0/6 Downloading TrinaxAI"
  if [ -d "$REPO_DIR" ]; then
    if [ ! -f "$REPO_DIR/rag_api.py" ] || [ ! -f "$REPO_DIR/pyproject.toml" ]; then
      print_err "Install directory exists but is not a TrinaxAI installation: $REPO_DIR"
      print_info "Choose another location with --install-dir PATH."
      exit 1
    fi
    print_ok "Existing TrinaxAI installation found at $REPO_DIR"
    # Reusing an older managed copy breaks later steps with obscure ImportErrors.
    existing_version="$(sed -n 's/^version = "\(.*\)"/\1/p' "$REPO_DIR/pyproject.toml" | head -1)"
    if [ -f "$REPO_DIR/.trinaxai-managed" ] && [ "$existing_version" != "${TRINAXAI_RELEASE_VERSION:-2.0.0}" ]; then
      print_err "The existing installation is version ${existing_version:-unknown}, not ${TRINAXAI_RELEASE_VERSION:-2.0.0}: $REPO_DIR"
      print_info "Update it with ./update.sh inside that folder, or move that folder aside and run the installer again."
      exit 1
    fi
    cd "$REPO_DIR"
  else
    mkdir -p "$(dirname "$REPO_DIR")"
    temp_dir="$(mktemp -d "${TMPDIR:-/tmp}/trinaxai.XXXXXX")"
    trap 'download_status=$?; rm -rf -- "$temp_dir"; (exit "$download_status"); pause_on_macos_failure' EXIT
    release_version="${TRINAXAI_RELEASE_VERSION:-2.0.0}"
    if [ -n "$release_version" ] && [[ ! "$release_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
      print_err "TRINAXAI_RELEASE_VERSION must be a semantic version."
      exit 2
    fi
    source_archive_name="TrinaxAI-${release_version}.tar.gz"
    default_source_archive_url="https://github.com/TrinaxCode/TrinaxAI/releases/download/v${release_version}/${source_archive_name}"
    source_url_override="${TRINAXAI_SOURCE_URL:-}"
    source_archive_url="${source_url_override:-$default_source_archive_url}"
    case "$source_archive_url" in
      https://*) ;;
      *) print_err "Source package URL must use HTTPS."; exit 2 ;;
    esac
    if [ -n "$source_url_override" ]; then
      source_checksum="$(printf '%s' "${TRINAXAI_SOURCE_SHA256:-}" | tr -d '[:space:]')"
      if [ -z "$source_checksum" ]; then
        print_err "TRINAXAI_SOURCE_URL requires TRINAXAI_SOURCE_SHA256."
        exit 2
      fi
    elif [ -n "${TRINAXAI_SOURCE_SHA256:-}" ]; then
      source_checksum="$(printf '%s' "$TRINAXAI_SOURCE_SHA256" | tr -d '[:space:]')"
    else
      source_checksum="$(curl -fsSL --retry 3 --connect-timeout 15 --max-time 60 \
        "https://github.com/TrinaxCode/TrinaxAI/releases/download/v${release_version}/SHA256SUMS" \
        | awk -v asset="$source_archive_name" '$2 == asset || $2 == "*" asset { print $1; exit }')"
    fi
    if [[ ! "$source_checksum" =~ ^[0-9a-fA-F]{64}$ ]]; then
      print_err "Could not obtain a valid SHA-256 for the source package."
      exit 2
    fi
    curl -fsSL --retry 3 --connect-timeout 15 --max-time 300 \
      -o "$temp_dir/trinaxai.tar.gz" "$source_archive_url"
    if command -v sha256sum >/dev/null 2>&1; then
      source_archive_digest="$(sha256sum "$temp_dir/trinaxai.tar.gz" | awk '{print $1}')"
    elif command -v shasum >/dev/null 2>&1; then
      source_archive_digest="$(shasum -a 256 "$temp_dir/trinaxai.tar.gz" | awk '{print $1}')"
    else
      print_err "sha256sum or shasum is required to verify the source package."
      exit 2
    fi
    source_archive_digest="$(printf '%s' "$source_archive_digest" | tr '[:upper:]' '[:lower:]')"
    source_checksum="$(printf '%s' "$source_checksum" | tr '[:upper:]' '[:lower:]')"
    if [ "$source_archive_digest" != "$source_checksum" ]; then
      print_err "The source package failed SHA-256 verification."
      exit 2
    fi
    extract_source_archive "$temp_dir/trinaxai.tar.gz" "$temp_dir/extracted"
    mv "$temp_dir/extracted/$SOURCE_ARCHIVE_ROOT" "$REPO_DIR"
    rm -rf -- "$temp_dir"
    trap pause_on_macos_failure EXIT
    MANAGED_INSTALL=1
    cd "$REPO_DIR"
    print_ok "Repository ready at $REPO_DIR"
  fi
else
  REPO_DIR="$SCRIPT_DIR"
fi

SCRIPT_DIR="$REPO_DIR"
cd "$SCRIPT_DIR"
if [ "$MANAGED_INSTALL" = "1" ]; then
  printf '%s\n' "Managed by the TrinaxAI installer." > .trinaxai-managed
fi

if [ "$OS" = "windows" ] && [ -f "install.ps1" ] && command -v powershell.exe >/dev/null 2>&1; then
  PS_ARGS=("-ExecutionPolicy" "Bypass" "-File" "$(pwd -W 2>/dev/null || pwd)/install.ps1")
  [ "$INTERACTIVE" = "1" ] && PS_ARGS+=("-Interactive")
  [ "$NONINTERACTIVE" = "1" ] && PS_ARGS+=("-NonInteractive")
  [ "$INSTALL_MODELS" = "1" ] || PS_ARGS+=("-NoModels")
  [ "$INSTALL_VISION" = "1" ] || PS_ARGS+=("-NoVision")
  [ "$INSTALL_VOICE" = "1" ] || PS_ARGS+=("-NoVoice")
  [ "$ENABLE_AUTOSTART" = "1" ] || PS_ARGS+=("-NoAutostart")
  [ "$ENABLE_AUTO_UPDATE" = "1" ] || PS_ARGS+=("-NoAutoUpdate")
  [ "$START_NOW" = "1" ] || PS_ARGS+=("-NoStart")
  [ "$LAN_ACCESS" = "1" ] && PS_ARGS+=("-LanAccess")
  [ "$LAN_ACCESS" = "0" ] && PS_ARGS+=("-NoLanAccess")
  [ -z "$PROFILE_OVERRIDE" ] || PS_ARGS+=("-Profile" "$PROFILE_OVERRIDE")
  [ -z "$LANGUAGE_EXPLICIT" ] || PS_ARGS+=("-Language" "$LANGUAGE")
  [ -z "$INSTALL_DIR" ] || PS_ARGS+=("-InstallDir" "$INSTALL_DIR")
  exec powershell.exe "${PS_ARGS[@]}"
fi

print_header "1/6 System Dependencies"

if [ "$OS" = "linux" ]; then
  install_linux_deps
  ensure_bubblewrap
  print_ok "Linux dependencies ready"
elif [ "$OS" = "macos" ]; then
  if ! command -v brew &>/dev/null; then
    print_info "Installing Homebrew..."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
    if [ -x /opt/homebrew/bin/brew ]; then
      eval "$(/opt/homebrew/bin/brew shellenv)"
    elif [ -x /usr/local/bin/brew ]; then
      eval "$(/usr/local/bin/brew shellenv)"
    fi
  fi
  if ! command -v brew &>/dev/null; then
    print_err "Homebrew is required but was not found. Install Homebrew and run the installer again."
    exit 1
  fi
  # A Homebrew owned by another user (e.g. after a Mac migration) fails mid-install with obscure lock errors.
  BREW_PREFIX="$(brew --prefix 2>/dev/null)"
  if [ -n "$BREW_PREFIX" ] && [ ! -w "$BREW_PREFIX" ]; then
    print_err "Homebrew is not writable by your user."
    print_info "Run this command in Terminal, then run the installer again:"
    echo "      sudo chown -R $(id -un) \"$BREW_PREFIX\""
    exit 1
  fi
  if ! brew install python@3.11 node curl openssl; then
    print_err "macOS dependencies could not be installed."
    exit 1
  fi
  print_ok "macOS dependencies ready"
elif [ "$OS" = "windows" ]; then
  print_warn "Windows detected. Please ensure you have:"
  print_info "  • Python 3.10+ from https://python.org"
  print_info "  • WSL2 recommended for full functionality"
fi

PYTHON_BIN=""
for candidate in python3.13 python3.12 python3.11 python3.10 python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; raise SystemExit(sys.version_info < (3, 10))' 2>/dev/null; then
    PYTHON_BIN="$(command -v "$candidate")"
    break
  fi
done
if [ -z "$PYTHON_BIN" ]; then
  print_err "Python 3.10 or newer was not found."
  exit 1
fi
if ! command -v node >/dev/null 2>&1 || ! node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 22 ? 0 : 1)' 2>/dev/null; then
  print_err "Node.js 22 or newer is required. Install an active Node.js LTS release and run the installer again."
  exit 1
fi
if ! command -v npm >/dev/null 2>&1; then
  print_err "npm was not found next to Node.js. Install the complete Node.js distribution and retry."
  exit 1
fi
print_ok "Runtime versions ready: $($PYTHON_BIN --version 2>&1), Node $(node --version)"

# ── Profile and .env ──
print_header "1.5/6 TrinaxAI Profile"
if ! hardware_data="$(hardware_recommendations "")"; then
  print_err "Could not detect hardware or calculate the recommended profile."
  exit 1
fi
IFS=$'\t' read -r AUTO_PROFILE RAM_GB PROFILE MODEL_GENERAL MODEL_CODE MODEL_DEEP MODEL_FAST EMBED_PRESET EMBED_MODEL EMBED_DIMS EMBED_BATCH EMBED_KEEP_ALIVE <<< "$hardware_data"
echo -e "  ${CYAN}$(tr_text 'Detected RAM'):${NC} ${RAM_GB:-unknown} GB"
echo -e "  ${CYAN}$(tr_text 'Recommended profile'):${NC} ${GREEN}${AUTO_PROFILE}${NC}"
echo ""
if [ -n "$PROFILE_OVERRIDE" ]; then
  case "$PROFILE_OVERRIDE" in
    8gb|16gb|32gb|64gb|128gb) PROFILE="$PROFILE_OVERRIDE";;
    *) print_warn "Unknown TRINAXAI_PROFILE=$PROFILE_OVERRIDE; using $AUTO_PROFILE"; PROFILE="$AUTO_PROFILE";;
  esac
elif [ "$INTERACTIVE" = "1" ]; then
  reply=$(ask "Setup mode: Normal recommended or Advanced manual? [N/a]")
  if [[ "$reply" =~ ^[Aa] ]]; then
    echo "$(tr_text '  1) 8gb     About 8GB RAM')"
    echo "$(tr_text '  2) 16gb    About 16GB RAM')"
    echo "$(tr_text '  3) 32gb    About 32GB RAM or capable GPU')"
    echo "$(tr_text '  4) 64gb    64GB+ RAM or powerful GPU')"
    echo "  5) 128gb   Workstation"
    reply=$(ask "Choose profile [default: $AUTO_PROFILE]")
    case "$reply" in
      1|8gb) PROFILE="8gb";;
      2|16gb) PROFILE="16gb";;
      3|32gb) PROFILE="32gb";;
      4|64gb) PROFILE="64gb";;
      5|128gb) PROFILE="128gb";;
      "") PROFILE="$AUTO_PROFILE";;
      *) PROFILE="$AUTO_PROFILE";;
    esac
  else
    PROFILE="$AUTO_PROFILE"
  fi
else
  PROFILE="$AUTO_PROFILE"
fi
print_ok "Automatic setup selected: profile=$PROFILE"

if ! hardware_data="$(hardware_recommendations "$PROFILE")"; then
  print_err "Could not calculate model recommendations for profile=$PROFILE."
  exit 1
fi
IFS=$'\t' read -r DETECTED_PROFILE RAM_GB SELECTED_PROFILE MODEL_GENERAL MODEL_CODE MODEL_DEEP MODEL_FAST EMBED_PRESET EMBED_MODEL EMBED_DIMS EMBED_BATCH EMBED_KEEP_ALIVE <<< "$hardware_data"
PROFILE="$SELECTED_PROFILE"
VISION_MODEL="$MODEL_GENERAL"

echo ""
echo -e "${CYAN}$(tr_text 'Model roles TrinaxAI needs:')${NC}"
echo "$(tr_text '  General chat: conversation and everyday questions')"
echo "$(tr_text '  Code/deep:    code, reasoning, refactors, project analysis')"
echo "$(tr_text '  Embeddings:   RAG indexing and semantic search')"
echo "$(tr_text '  Vision:       image and screenshot analysis')"
reply="r"
if [ "$INTERACTIVE" = "1" ]; then
  reply=$(ask "Use recommended Ollama models, or configure your own? [R/o]")
fi
if [[ "$reply" =~ ^[Oo]$ ]]; then
  MODEL_GENERAL="$(ask_default "General chat model" "$MODEL_GENERAL")"
  MODEL_CODE="$(ask_default "Code model" "$MODEL_CODE")"
  MODEL_DEEP="$(ask_default "Deep analysis model" "$MODEL_DEEP")"
  MODEL_FAST="$(ask_default "Fast model" "$MODEL_FAST")"
  EMBED_MODEL="$(ask_default "Embedding model for RAG" "$EMBED_MODEL")"
  VISION_MODEL="$(ask_default "Vision/image model" "$VISION_MODEL")"
fi

if [ "$LEGACY_LAN_SYSTEM_REQUEST" = "1" ]; then
  print_warn "Deprecated LAN system option ignored; host administration stays localhost-only."
fi
ENABLE_LAN_SYSTEM=0

LAN_IP="$(lan_ip)"
LAN_HOSTNAME="$(short_hostname)"
if [ -L .env ]; then
  print_err "Refusing to write .env through a symbolic link."
  exit 1
fi
if [ -f .env ]; then
  print_ok ".env already exists; preserving the existing configuration"
  if [ -n "$PROFILE_OVERRIDE" ]; then
    for entry in "TRINAXAI_PROFILE=$PROFILE" "TRINAXAI_MODEL_GENERAL=$MODEL_GENERAL" \
      "TRINAXAI_MODEL_CODE=$MODEL_CODE" "TRINAXAI_MODEL_DEEP=$MODEL_DEEP" "TRINAXAI_MODEL_FAST=$MODEL_FAST" \
      "TRINAXAI_EMBED_PRESET=$EMBED_PRESET" "TRINAXAI_EMBED=$EMBED_MODEL" "TRINAXAI_EMBED_DIMS=$EMBED_DIMS" \
      "TRINAXAI_EMBED_BATCH=$EMBED_BATCH" "TRINAXAI_EMBED_KEEP_ALIVE=$EMBED_KEEP_ALIVE" \
      "VITE_TRINAXAI_VISION_MODEL=$VISION_MODEL"; do
      set_env_file_value "${entry%%=*}" "${entry#*=}" || exit 1
    done
  fi
  merge_cors_origins
  if [ -n "$LAN_ACCESS" ]; then
    if [ "$LAN_ACCESS" = "1" ]; then set_env_file_value TRINAXAI_PWA_HOST 0.0.0.0; else set_env_file_value TRINAXAI_PWA_HOST 127.0.0.1; fi \
      || print_warn "Could not update TRINAXAI_PWA_HOST in .env; set it by hand (0.0.0.0 allows other devices)."
  fi
  set_env_file_value TRINAXAI_INSTALL_VOICE "$INSTALL_VOICE" \
    || print_warn "Could not save TRINAXAI_INSTALL_VOICE in .env; updates will install voice by default."
else
  old_umask="$(umask)"
  umask 077
  env_tmp="$(mktemp "$SCRIPT_DIR/.env.tmp.XXXXXX")"
  cat > "$env_tmp" <<EOF
# TrinaxAI — Generated configuration ($(date +%Y-%m-%d))
# See .env.example for all available options.

# Profile (auto-detected: $AUTO_PROFILE, RAM: ${RAM_GB:-unknown} GB)
TRINAXAI_HOME="$SCRIPT_DIR"
TRINAXAI_LANG=$LANGUAGE
TRINAXAI_PROFILE=$PROFILE
TRINAXAI_PERFORMANCE_MODE=fast

# Network
TRINAXAI_HOST=127.0.0.1
TRINAXAI_PORT=3333
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_HOST=127.0.0.1:11434
TRINAXAI_FRONTEND_URL=https://localhost:3334
TRINAXAI_FRONTEND_MODE=serve
TRINAXAI_RAG_HTTPS=1
TRINAXAI_RAG_TARGET=https://127.0.0.1:3333
VITE_TRINAXAI_RAG_TARGET=https://127.0.0.1:3333

# Model fleet (auto-router enabled by default)
TRINAXAI_MODEL_GENERAL=$MODEL_GENERAL
TRINAXAI_MODEL_CODE=$MODEL_CODE
TRINAXAI_MODEL_DEEP=$MODEL_DEEP
TRINAXAI_MODEL_FAST=$MODEL_FAST
TRINAXAI_AUTO_ROUTE=1

# Embeddings
TRINAXAI_EMBED_PRESET=$EMBED_PRESET
TRINAXAI_EMBED=$EMBED_MODEL
TRINAXAI_EMBED_DIMS=$EMBED_DIMS
TRINAXAI_EMBED_BATCH=$EMBED_BATCH
TRINAXAI_EMBED_KEEP_ALIVE=$EMBED_KEEP_ALIVE

# Vision
VITE_TRINAXAI_VISION_MODEL=$VISION_MODEL

# Reranking (off by default — enable for better precision)
TRINAXAI_RERANK=0

# Network: 127.0.0.1 = this computer only; 0.0.0.0 = other devices on your local network can open the PWA.
# Change it later with: trinaxai network refresh
TRINAXAI_PWA_HOST=$([ "$LAN_ACCESS" = "1" ] && echo 0.0.0.0 || echo 127.0.0.1)

# Voice (speech-to-text, call mode): 0 = skipped with --no-voice; updates keep this choice.
TRINAXAI_INSTALL_VOICE=$INSTALL_VOICE

# Security
TRINAXAI_CORS_ORIGINS=https://localhost:3334,http://localhost:3334,https://127.0.0.1:3334,http://127.0.0.1:3334,https://localhost:3335,http://localhost:3335,https://127.0.0.1:3335,http://127.0.0.1:3335,https://$LAN_HOSTNAME.local:3334,http://$LAN_HOSTNAME.local:3334,https://$LAN_HOSTNAME.local:3335,http://$LAN_HOSTNAME.local:3335${LAN_IP:+,https://$LAN_IP:3334,http://$LAN_IP:3334,https://$LAN_IP:3335,http://$LAN_IP:3335}
TRINAXAI_ALLOW_LAN_SYSTEM=$ENABLE_LAN_SYSTEM
TRINAXAI_ADMIN_TOKEN=$ADMIN_TOKEN

# Indexing
TRINAXAI_INDEX_DIR="$SCRIPT_DIR/local_sources"
EOF
  if [ "$PROFILE" = "64gb" ]; then
    cat >> "$env_tmp" <<'EOF'
TRINAXAI_NUM_CTX=16384
TRINAXAI_EMBED_WORKERS=6
EOF
  elif [ "$PROFILE" = "32gb" ]; then
    cat >> "$env_tmp" <<'EOF'
TRINAXAI_NUM_CTX=8192
TRINAXAI_EMBED_WORKERS=4
EOF
  fi
  chmod 600 "$env_tmp"
  mv -f -- "$env_tmp" .env
  env_tmp=""
  umask "$old_umask"
  print_ok ".env written with profile=$PROFILE"
fi

ensure_https_certificate

# ── 2. Ollama ──
print_header "2/6 Ollama (Local AI Engine)"

if command -v ollama &>/dev/null; then
  print_ok "Ollama already installed"
else
  print_info "Installing Ollama..."
  if [ "$OS" = "linux" ]; then
    curl -fsSL https://ollama.com/install.sh | sh
  elif [ "$OS" = "macos" ]; then
    brew install ollama
  elif [ "$OS" = "windows" ]; then
    print_err "Ollama is not installed. Download it from: https://ollama.com/download/windows"
    exit 1
  fi
  command -v ollama >/dev/null 2>&1 || {
    print_err "Ollama installation completed without a usable ollama command."
    exit 1
  }
  print_ok "Ollama installed"
fi
if ! ensure_ollama_running; then
  print_err "Ollama is not ready on http://localhost:11434."
  exit 1
fi
print_ok "Ollama API ready"

# Voice (speech-to-text + call mode) is installed by default with hashes; a failure only leaves
# voice unavailable, never the whole installation. The lock is a full closure, hence --no-deps.
install_voice_dependencies() {
  if [ "$INSTALL_VOICE" != "1" ]; then
    print_info "Voice dependencies skipped (--no-voice). Add them later with: TRINAXAI_INSTALL_VOICE=1 trinaxai update"
    return 0
  fi
  if [ ! -f requirements-voice.lock ]; then
    print_warn "requirements-voice.lock not found; voice dependencies were not installed"
    return 0
  fi
  if python -m pip install --require-hashes --no-deps -r requirements-voice.lock; then
    print_ok "Voice dependencies installed (speech-to-text and call mode)"
  else
    print_warn "Voice dependencies could not be installed; text chat still works. Retry with: trinaxai update (trinaxai doctor shows the voice status)"
  fi
}

# ── 3. Python Environment ──
print_header "3/6 Python Virtual Environment"

cd "$SCRIPT_DIR"

if [ ! -d ".venv" ]; then
  "$PYTHON_BIN" -m venv .venv || {
    print_err "Could not create Python virtual environment."
    print_info "Install Python 3.10+ with venv support, then rerun ./install.sh"
    exit 1
  }
fi

if [ -f ".venv/bin/activate" ]; then
  source .venv/bin/activate
elif [ -f ".venv/Scripts/activate" ]; then
  source .venv/Scripts/activate
else
  print_err "Virtual environment exists but activation script was not found."
  exit 1
fi

python -m pip install --upgrade pip

if [ -f "requirements.lock" ]; then
  python -m pip install --require-hashes -r requirements.lock
  print_ok "Locked Python packages installed"
elif [ -f "requirements.txt" ]; then
  python -m pip install -r requirements.txt
  print_ok "Python packages installed"
else
  print_warn "requirements.txt not found - skipping"
fi

python -m pip install -e .
print_ok "TrinaxAI CLI installed in editable mode"

install_voice_dependencies

if [ -f "$SCRIPT_DIR/scripts/generate_continue_config.py" ]; then
  python "$SCRIPT_DIR/scripts/generate_continue_config.py" --root "$SCRIPT_DIR" --install-user-config
  print_ok "Continue configuration generated for profile=$PROFILE"
fi

if [ "$OS" = "linux" ] || [ "$OS" = "macos" ]; then
  mkdir -p "$HOME/.local/bin"
  CLI_TARGET="$SCRIPT_DIR/.venv/bin/trinaxai"
  if [ -x "$CLI_TARGET" ]; then
    ln -sfn "$CLI_TARGET" "$HOME/.local/bin/trinaxai"
    print_ok "CLI command linked: $HOME/.local/bin/trinaxai"
    ensure_cli_path
  else
    print_warn "CLI entry point was not found at $CLI_TARGET"
  fi
fi

# ── 4. PWA Frontend ──
print_header "4/6 PWA Frontend"

if [ -d "chat-pwa" ] && [ -f "chat-pwa/package.json" ] && [ -f "chat-pwa/package-lock.json" ]; then
  cd chat-pwa
  if command -v node &>/dev/null && command -v npm &>/dev/null; then
    if ! run_npm_ci; then
      print_err "PWA dependency installation failed."
      exit 1
    fi
    if ! npm run build; then
      print_err "PWA build failed - retry with: cd chat-pwa && npm run build"
      exit 1
    fi
    if [ ! -f dist/index.html ]; then
      print_err "PWA build completed without dist/index.html"
      exit 1
    fi
    print_ok "PWA build ready"
  else
    print_err "Node.js 22+ and npm are required to build the PWA. Install them from https://nodejs.org"
    exit 1
  fi
  cd ..
else
  print_err "chat-pwa/package.json and package-lock.json are required for the PWA."
  exit 1
fi

# ── 5. Default Models ──
print_header "5/6 AI Models"

DISK_GB="$(free_disk_gb)"
if [ "${DISK_GB:-0}" -gt 0 ] && [ "$DISK_GB" -lt 12 ]; then
  print_warn "Only ${DISK_GB}GB free. Model downloads may fail; free disk space before pulling large models."
fi

configured_models

echo ""
echo -e "${YELLOW}$(tr_text 'TrinaxAI works best with these models:')${NC}"
echo "  $(tr_text 'General chat:')   $MODEL_GENERAL"
echo "  $(tr_text 'Code/router:')    $MODEL_CODE"
echo "  $(tr_text 'Deep analysis:')  $MODEL_DEEP"
echo "  $(tr_text 'Embeddings:')     $EMBED_MODEL"
echo "  $(tr_text 'Vision (lazy):')  $VISION_MODEL"
echo ""

if [ "$INSTALL_MODELS" = "1" ] && [ "$PREFS_COLLECTED" != "1" ]; then
  if ask_yes_no "Download the configured Ollama models now? Choose N to defer model downloads." y; then
    INSTALL_MODELS=1
  else
    INSTALL_MODELS=0
  fi
fi

if [ "$INSTALL_MODELS" = "1" ]; then
  if ensure_ollama_running; then
    for model in "${MODELS[@]}"; do
      echo "  $(tr_text 'Pulling') $model..."
      if ! ollama pull "$model" || ! ollama_model_installed "$model"; then
        print_err "$(tr_text 'Model pull failed:') $model"
        exit 1
      fi
      print_ok "$model"
    done

    print_info "Vision model $VISION_MODEL will download on first image analysis."
  else
    print_err "Ollama is not available; required models cannot be prepared."
    exit 1
  fi
else
  print_info "Skipping model downloads; model preparation is deferred."
fi
if [ "$INSTALL_MODELS" = "1" ]; then
  if ! verify_models; then
    print_err "Required Ollama models are not ready. Re-run without --no-models or pull the configured models."
    exit 1
  fi
else
  print_info "Model downloads deferred; run the installer again when you are ready."
fi

# ── 6. Auto-Start Service ──
print_header "6/6 Auto-Start on Boot"

if [ "$START_NOW" = "1" ]; then
  if [ "$PREFS_COLLECTED" = "1" ] || ask_yes_no "Start TrinaxAI now after install?" y; then
    print_info "Starting TrinaxAI services..."
    if ! python service_manager.py start --base-dir "$SCRIPT_DIR"; then
      print_err "TrinaxAI services failed to start."
      exit 1
    fi
    if ! assert_runtime_ready; then
      exit 1
    fi
  else
    START_NOW=0
    print_info "Start skipped. Run ./startup_ai.sh or trinaxai start when ready."
  fi
fi

if [ "$START_NOW" = "1" ] && [ "$ENABLE_AUTOSTART" = "1" ] && [ "$PREFS_COLLECTED" != "1" ]; then
  echo ""
  echo -e "${YELLOW}$(tr_text 'Start TrinaxAI automatically when your computer turns on?')${NC}"
  echo "$(tr_text 'You can change this later in the PWA Settings page.')"
  if ask_yes_no "Enable auto-start on boot?" y; then
    ENABLE_AUTOSTART=1
  else
    ENABLE_AUTOSTART=0
  fi
fi

if [ "$ENABLE_AUTO_UPDATE" = "1" ] && [ -f "$SCRIPT_DIR/scripts/auto_update.py" ]; then
  print_info "Enabling safe weekly updates from GitHub..."
  python scripts/auto_update.py enable --base-dir "$SCRIPT_DIR" && \
    print_ok "Automatic updates enabled (weekly)" || \
    print_warn "Could not enable the weekly task. Run: python scripts/auto_update.py enable"
fi

if [ "$START_NOW" = "1" ] && [ "$ENABLE_AUTOSTART" = "1" ]; then
  python service_manager.py enable-autostart --base-dir "$SCRIPT_DIR" && \
    print_ok "Auto-start enabled" || \
    print_warn "Could not enable auto-start automatically. Use: python service_manager.py enable-autostart --base-dir \"$SCRIPT_DIR\""
elif [ "$START_NOW" != "1" ]; then
  print_info "Auto-start skipped because TrinaxAI was not started. Enable it after starting TrinaxAI."
else
  print_info "Auto-start skipped. Enable it later in PWA Settings."
fi

# ── Done ──
echo ""
if [ "$START_NOW" = "1" ]; then
  echo -e "${GREEN}${BOLD}$(tr_text 'TrinaxAI is ready!')${NC}"
  echo ""
  echo -e "${BOLD}${CYAN}$(tr_text 'Open TrinaxAI at')${NC}"
  echo -e "  ${BLUE}$(tr_text 'Localhost'):${NC}     https://localhost:3334"
  if [ "$(env_file_value TRINAXAI_PWA_HOST)" != "0.0.0.0" ]; then
    echo -e "  ${BLUE}$(tr_text 'LAN / Red local'):${NC} $(tr_text 'This computer only. To allow other devices later, run: trinaxai network refresh')"
  elif [ -n "${LAN_IP:-}" ]; then
    echo -e "  ${BLUE}$(tr_text 'LAN / Red local'):${NC} https://${LAN_IP}:3334"
  else
    if [ "$LANGUAGE" = "es" ]; then
      echo -e "  ${BLUE}LAN / Red local:${NC} https://[TU-IP-LAN]:3334"
    else
      echo -e "  ${BLUE}LAN:${NC}             https://[YOUR-LAN-IP]:3334"
    fi
  fi
  echo -e "  ${BLUE}$(tr_text 'RAG health'):${NC}    https://localhost:3333/health"
  echo -e "  ${BLUE}$(tr_text 'Ollama API'):${NC}    http://localhost:11434"
else
  echo -e "${YELLOW}${BOLD}$(tr_text 'Installation prepared; TrinaxAI is not running.')${NC}"
fi
echo ""
echo -e "  ${BLUE}$(tr_text 'Quick start'):${NC}   ./startup_ai.sh"
echo -e "  ${BLUE}$(tr_text 'CLI'):${NC}           trinaxai"
echo -e "  ${BLUE}$(tr_text 'New terminal'):${NC}  $(tr_text 'Open one if your current shell cannot find the new CLI yet')"
echo -e "  ${BLUE}$(tr_text 'Shutdown'):${NC}     ./shutdown_ai.sh"
echo -e "  ${BLUE}Doctor:${NC}         trinaxai doctor"
echo -e "  ${BLUE}$(tr_text 'System test'):${NC}   python test_system.py --verbose"
echo -e "  ${BLUE}$(tr_text 'Updates'):${NC}       $(tr_text 'Automatic check every week')"
echo -e "  ${BLUE}$(tr_text 'Docs'):${NC}         https://github.com/TrinaxCode/TrinaxAI"
echo ""
if [ "$START_NOW" = "1" ] && [ "$(env_file_value TRINAXAI_PWA_HOST)" = "0.0.0.0" ]; then
  echo -e "  ($(tr_text 'Same WiFi network required. Check firewall: ports 3333, 3334'))"
  echo -e "  $(tr_text 'Other devices: trust the certificate (trinaxai network), then pair with a one-time code from Settings > Advanced.')"
  echo ""
fi
echo -e "  ${YELLOW}$(tr_text 'LAN system control remains localhost-only')${NC}"
echo ""
echo -e "  ${YELLOW}$(tr_text 'Star the repo'):${NC} github.com/TrinaxCode/TrinaxAI"
echo -e "  ${GREEN}$(tr_text '100% open source - AGPL-3.0-or-later')${NC}"
echo ""
