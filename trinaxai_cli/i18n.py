"""English/Spanish localization for human-facing CLI output."""

from __future__ import annotations

import os
import re
from typing import Any

Lang = str

MESSAGES: dict[str, tuple[str, str]] = {
    "warning_rich": (
        "warning: 'rich' is not installed; falling back to plain text output. Install with: pip install rich",
        "aviso: 'rich' no está instalado; se usará texto plano. Instala con: pip install rich",
    ),
    "failure_generic": (
        "{action} could not be completed. Try again; other commands remain available.",
        "No se pudo completar {action}. Inténtalo de nuevo; los demás comandos siguen disponibles.",
    ),
    "command_exception": (
        "TrinaxAI could not complete '{name}'. Other commands remain available; try again or use --verbose.",
        "TrinaxAI no pudo completar '{name}'. Los demás comandos siguen disponibles; inténtalo de nuevo o usa --verbose.",
    ),
    "interrupted": ("interrupted.", "interrumpido."),
    "choose_hint": ("Choose [{default}] (q to cancel):", "Elige [{default}] (q para cancelar):"),
    "status_interrupt_hint": ("Ctrl-C to interrupt", "Ctrl-C para interrumpir"),
    "status_working": ("Working…", "Trabajando…"),
    "perm_title": ("Allow {action}?", "¿Permitir {action}?"),
    "perm_yes": ("Yes", "Sí"),
    "perm_no": ("No", "No"),
    "perm_always_edits": (
        "Yes, and accept edits for the rest of this session",
        "Sí, y aceptar ediciones el resto de la sesión",
    ),
    "perm_always_rule": (
        "Yes, and don't ask again for `{rule}` this session",
        "Sí, y no volver a preguntar por `{rule}` en esta sesión",
    ),
    "perm_git_network": (
        "This contacts a remote with your own git credentials.",
        "Esto contacta un remoto con tus propias credenciales de git.",
    ),
    "perm_plan_blocked": (
        "Plan mode is on: nothing was changed. Describe the plan instead.",
        "Modo plan activo: no se cambió nada. Describe el plan.",
    ),
    "perm_noninteractive": (
        "No terminal to ask: action refused. Use --permission-mode accept-edits or --yolo.",
        "No hay terminal para preguntar: acción rechazada. Usa --permission-mode accept-edits o --yolo.",
    ),
    "cancelled": ("Cancelled.", "Cancelado."),
    "starting": ("Starting TrinaxAI services...", "Iniciando los servicios de TrinaxAI..."),
    "updating": ("Updating TrinaxAI...", "Actualizando TrinaxAI..."),
    "no_connection": (
        "Is TrinaxAI running? Start it with: trinaxai start",
        "¿Está TrinaxAI encendido? Inícialo con: trinaxai start",
    ),
    "start_hint": ("Start TrinaxAI with: trinaxai start", "Inicia TrinaxAI con: trinaxai start"),
    "no_collections": ("No collections.", "No hay colecciones."),
    "no_memories": ("No memories.", "No hay memorias."),
    "no_files": ("No files in collection '{collection}'.", "No hay archivos en la colección '{collection}'."),
    "no_chunks": ("No chunks.", "No hay chunks."),
    "name_required": ("Name required.", "El nombre es obligatorio."),
    "text_required": ("Text required.", "El texto es obligatorio."),
    "collection_id_required": ("Collection id required.", "El ID de la colección es obligatorio."),
    "memory_id_required": ("Memory id required.", "El ID de la memoria es obligatorio."),
    "collection_not_found": ("Collection '{collection}' does not exist.", "La colección '{collection}' no existe."),
    "delete_default": ("Cannot delete the 'default' collection.", "No se puede eliminar la colección 'default'."),
    "invalid_workspace": (
        "workspace does not exist or is not a directory: {path}",
        "el workspace no existe o no es una carpeta: {path}",
    ),
    "ask_usage": (
        'Usage: trinaxai ask "your question" or echo "your question" | trinaxai ask',
        'Uso: trinaxai ask "tu pregunta" o echo "tu pregunta" | trinaxai ask',
    ),
    "stdin_limit": ("stdin prompt exceeds the 1 MiB limit.", "la pregunta de stdin supera el límite de 1 MiB."),
    "index_usage": ("Usage: trinaxai index /path/to/project", "Uso: trinaxai index /ruta/al/proyecto"),
    "indexing": (
        "Indexing {path} into collection '{collection}' (append={append})...",
        "Indexando {path} en la colección '{collection}' (append={append})...",
    ),
    "index_complete": (
        "Indexing completed and the live RAG index was reloaded.",
        "La indexación terminó y el índice RAG activo fue recargado.",
    ),
    "watcher_stopped": ("Watcher is not running.", "El watcher no está activo."),
    "pairing_none": ("No paired devices.", "No hay dispositivos vinculados."),
    "pairing_warning": (
        "The code is single-use. Verify the device name after it connects.",
        "El código solo se puede usar una vez. Verifica el nombre del dispositivo cuando se conecte.",
    ),
    "network_cancelled": ("Cancelled.", "Cancelado."),
    "method_not_allowed": ("Method not allowed.", "Método no permitido."),
    "query_required": (
        'Say what to research: trinaxai research "your question" (or --query).',
        'Indica qué investigar: trinaxai research "tu pregunta" (o --query).',
    ),
    "file_path_required": ("File path required (use --file).", "Indica la ruta del archivo (usa --file)."),
    "service_start": ("Starting TrinaxAI services...", "Iniciando los servicios de TrinaxAI..."),
    "service_stop": ("Stopping TrinaxAI services...", "Deteniendo los servicios de TrinaxAI..."),
    "stop_all_target": (
        "all TrinaxAI services including the PWA",
        "todos los servicios de TrinaxAI, incluida la PWA",
    ),
    "stop_ai_target": ("AI services", "los servicios de IA"),
    "stop_confirm": ("Stop {target}?", "¿Detener {target}?"),
    "stopping": ("Stopping {target}...", "Deteniendo {target}..."),
    "service_manager": ("Service manager", "Administrador de servicios"),
    "not_found_value": ("(not found)", "(no encontrado)"),
    "unset_value": ("(unset)", "(no definido)"),
    "cancelled_lower": ("cancelled.", "cancelado."),
    "memory_text_prompt": ("Memory text", "Texto de memoria"),
    "memory_id_prompt": ("Memory id (or prefix)", "ID de memoria (o prefijo)"),
    "collection_name_prompt": ("Collection name", "Nombre de colección"),
    "collection_id_prompt": ("Collection id", "ID de colección"),
    "active_collection_prompt": ("Collection id to activate", "ID de colección que activar"),
    "agent_prompt": ("agent", "agente"),
    "select_number": ("Select number (or q to cancel)", "Selecciona un número (o q para cancelar)"),
    "conversation_cleared": ("Conversation cleared.", "Conversación borrada."),
    "not_found": ("Not found.", "No encontrado."),
    "deleted": ("Deleted.", "Eliminado."),
    "status_ok": ("ok", "correcto"),
    "status_running": ("running", "activo"),
    "status_stopped": ("stopped", "detenido"),
    "status_pending": ("pending", "pendiente"),
    "status_failed": ("failed", "falló"),
    "status_passed": ("passed", "correcto"),
    "status_warning": ("warning", "aviso"),
    "status_healthy": ("healthy", "saludable"),
    "status_unhealthy": ("unhealthy", "no saludable"),
    "slash_commands_title": ("Slash commands:", "Comandos slash:"),
    "installed_models_title": ("Installed TrinaxAI models:", "Modelos de TrinaxAI instalados:"),
    "model_usage_title": ("Use this model in:", "Usa este modelo en:"),
    "rag_collections_title": ("PWA collections available for RAG:", "Colecciones PWA disponibles para RAG:"),
    "collections_title": ("Collections", "Colecciones"),
    "paired_devices_title": ("Paired devices", "Dispositivos vinculados"),
    "models_title": ("TrinaxAI models", "Modelos de TrinaxAI"),
    "config_title": ("TrinaxAI config", "Configuración de TrinaxAI"),
    "doctor_title": ("TrinaxAI doctor", "Doctor de TrinaxAI"),
    "python_package": ("Python package", "Paquete de Python"),
    "agent_shell_sandbox": ("Agent shell sandbox", "Sandbox de la terminal del agente"),
    "service_unreachable": (
        "Cannot reach the local TrinaxAI service. Start it with: trinaxai start",
        "No se puede conectar con el servicio local de TrinaxAI. Inícialo con: trinaxai start",
    ),
    "lan_allowed": (
        "Access from other devices: allowed (each device must be paired)",
        "Acceso desde otros dispositivos: permitido (cada dispositivo debe vincularse)",
    ),
    "lan_this_computer": (
        "Access from other devices: this computer only",
        "Acceso desde otros dispositivos: solo este equipo",
    ),
    "lan_off_hint": (
        "Use 'trinaxai network off' to keep TrinaxAI on this computer only.",
        "Usa 'trinaxai network off' para mantener TrinaxAI solo en este equipo.",
    ),
    "lan_enable_hint": (
        "To open TrinaxAI from a phone or another computer, run: trinaxai network refresh",
        "Para abrir TrinaxAI desde un teléfono u otro equipo, ejecuta: trinaxai network refresh",
    ),
    "lan_already_off": (
        "Already limited to this computer; nothing to change.",
        "Ya está limitado a este equipo; no hay nada que cambiar.",
    ),
    "lan_off_confirm": ("Keep TrinaxAI on this computer only?", "¿Mantener TrinaxAI solo en este equipo?"),
    "lan_off_done": ("TrinaxAI is now limited to this computer.", "TrinaxAI quedó limitado a este equipo."),
    "lan_off_restart": ("Restart TrinaxAI to apply it.", "Reinicia TrinaxAI para aplicarlo."),
    "lan_off_saved": (
        "Configuration saved. Restart the PWA and RAG services to apply it.",
        "Configuración guardada. Reinicia la PWA y la API RAG para aplicarla.",
    ),
    "sandbox_available": (
        "bubblewrap sandbox available (networkless)",
        "sandbox bubblewrap disponible (sin red)",
    ),
    "sandbox_available_macos": (
        "macOS Seatbelt sandbox available (networkless)",
        "sandbox Seatbelt de macOS disponible (sin red)",
    ),
    "sandbox_macos_blocked": (
        "terminal tool disabled: macOS 'sandbox-exec' is unavailable or blocked (file tools still work)",
        "terminal desactivada: 'sandbox-exec' de macOS no está disponible o está bloqueado (las herramientas de archivos siguen funcionando)",
    ),
    "sandbox_unsupported_os": (
        "terminal tool disabled: OS command sandbox exists only on Linux and macOS (file tools still work)",
        "terminal desactivada: el sandbox de comandos solo existe en Linux y macOS (las herramientas de archivos siguen funcionando)",
    ),
    "sandbox_needs_bubblewrap": (
        "terminal tool disabled: install the 'bubblewrap' package (file tools still work)",
        "terminal desactivada: instala el paquete 'bubblewrap' (las herramientas de archivos siguen funcionando)",
    ),
    "cli_import_works": ("CLI import works", "La importación de la CLI funciona"),
    "install_root_label": ("Install root", "Raíz de instalación"),
    "ollama_command": ("Ollama command", "Comando de Ollama"),
    "services": ("Services", "Servicios"),
    "frontend_mode": ("Frontend mode", "Modo del frontend"),
    "backend_bind": ("Backend bind", "Vinculación del backend"),
    "rag_api": ("RAG API", "API RAG"),
    "index_built": ("Index built", "Índice construido"),
    "projects": ("Projects", "Proyectos"),
    "usage_stats": ("Usage stats", "Estadísticas de uso"),
    "ok_upper": ("OK", "CORRECTO"),
    "fail_upper": ("FAIL", "FALLÓ"),
    "ready": ("ready", "listo"),
    "none": ("none", "ninguno"),
    "no_service_status": ("no service status", "sin estado de servicios"),
    "running_api_detected": ("running API detected", "API activa detectada"),
    "install_start_ollama": ("install/start Ollama", "instala/inicia Ollama"),
    "loopback_or_enforced": ("loopback or enforced", "loopback o forzado"),
    "unsafe_non_loopback_listener": (
        "unsafe non-loopback listener",
        "escucha no segura fuera de loopback",
    ),
    "memory_summary_title": ("Memory summary", "Resumen de memoria"),
    "current_summary_title": ("Current summary", "Resumen actual"),
    "subquestions_title": ("Sub-questions", "Subpreguntas"),
    "agent_title": ("TrinaxAI Agent", "Agente de TrinaxAI"),
    "welcome_title": ("Welcome to TrinaxAI", "Bienvenido a TrinaxAI"),
    "table_setting": ("setting", "configuración"),
    "table_value": ("value", "valor"),
    "table_model": ("model", "modelo"),
    "table_status": ("status", "estado"),
    "table_detail": ("detail", "detalle"),
    "table_check": ("check", "comprobación"),
    "table_id": ("id", "id"),
    "table_name": ("name", "nombre"),
    "table_installed": ("installed", "instalado"),
    "table_recommended": ("recommended", "recomendado"),
    "table_file": ("file", "archivo"),
    "table_size": ("size", "tamaño"),
    "table_mtime": ("mtime", "modificado"),
    "table_created": ("created", "creado"),
    "table_text": ("text", "texto"),
    "provide_either_collection": (
        "Provide either --collection-id or --name, not both.",
        "Indica --collection-id o --name, no ambos.",
    ),
    "cancelled_title": ("Cancelled.", "Cancelado."),
    "index_timeout": (
        "Indexing timed out; the indexer process group was stopped.",
        "La indexación agotó el tiempo; se detuvo el grupo de procesos del indexador.",
    ),
    "vault_required": ("--vault PATH is required.", "--vault PATH es obligatorio."),
    "local_ai_request": ("Local AI request", "Solicitud a la IA local"),
    "agent_setup": ("Agent setup", "Configuración del agente"),
    "agent_task": ("Agent task", "Tarea del agente"),
    "list_models": ("List Ollama models", "Listar modelos de Ollama"),
    "list_collections": ("List PWA collections", "Listar colecciones de la PWA"),
    "watch_status": ("Watch status", "Estado del watcher"),
    "research_action": ("Research", "Investigación"),
    "index_action": ("Index", "Indexación"),
    "load_session": ("Load session", "Cargar sesión"),
    "write_export": ("Write export", "Escribir exportación"),
    # ── Actions shown through ui.failure / agent turns ──
    "brand_tagline": (
        "Local-first AI in your terminal | chat | search | research | agent",
        "IA local-first en tu terminal | chat | búsqueda | investigación | agente",
    ),
    "action_agent": ("Agent", "Agente"),
    "action_memory": ("Memory", "Memoria"),
    "action_collections": ("Collections", "Colecciones"),
    "action_model_listing": ("Model listing", "Listado de modelos"),
    "action_network_refresh": ("Network refresh", "Renovación de red"),
    "action_service_manager": ("Service manager", "Administrador de servicios"),
    # ── Chat / agent runtime messages ──
    "agent_degraded": (
        "Agent response is degraded: the model request failed, so the displayed answer may be incomplete.",
        "La respuesta del agente está degradada: la solicitud al modelo falló, así que la respuesta mostrada puede estar incompleta.",
    ),
    "chat_file_requires_prompt": (
        "chat --file requires --prompt because interactive attachment turns are not supported",
        "chat --file requiere --prompt porque los turnos interactivos con archivos adjuntos no son compatibles",
    ),
    "file_attachments_ollama_only": (
        "file attachments use direct Ollama; omit --engine rag and --collections",
        "los archivos adjuntos usan Ollama directo; omite --engine rag y --collections",
    ),
    "web_provider_hint": (
        "Configure a web provider with TRINAXAI_WEB_SEARCH_PROVIDER (brave/searxng).",
        "Configura un proveedor web con TRINAXAI_WEB_SEARCH_PROVIDER (brave/searxng).",
    ),
    "thinking_usage": (
        "Use /thinking on, /thinking off, or /thinking toggle.",
        "Usa /thinking on, /thinking off o /thinking toggle.",
    ),
    "thinking_enabled": (
        "Thinking mode enabled. Reasoning is still skipped for simple turns.",
        "Modo de razonamiento activado. El razonamiento se sigue omitiendo en los turnos simples.",
    ),
    "thinking_disabled": (
        "Thinking mode disabled. Provider reasoning will not run.",
        "Modo de razonamiento desactivado. El razonamiento del proveedor no se ejecutará.",
    ),
    "no_answer": ("(no answer)", "(sin respuesta)"),
    "run_command_preview": ("  - run command:", "  - ejecutar comando:"),
    "write_preview": ("  - write {path} ({chars} chars)", "  - escribir {path} ({chars} caracteres)"),
    "edit_preview": ("  - edit {path}", "  - editar {path}"),
    "network_refresh_confirm": (
        "Refresh HTTPS and allow the current local network?",
        "¿Renovar HTTPS y permitir la red local actual?",
    ),
    "interrupted_title": ("Interrupted.", "Interrumpido."),
    "you_label": ("You", "Tú"),
    "spinner_done": ("done", "listo"),
    "page_abbrev": ("p.", "pág."),
    "cd_invalid_quoting": ("cd: unbalanced quotes in the path", "cd: comillas desbalanceadas en la ruta"),
    "malformed_config": (
        "Malformed config at {path}: {error}; using defaults",
        "Configuración inválida en {path}: {error}; se usarán los valores predeterminados",
    ),
    "malformed_session_line": (
        "warning: skipping malformed session line in {path}: {error}",
        "aviso: se omite una línea de sesión con formato inválido en {path}: {error}",
    ),
    # ── Document indexer output (index.py, trinaxai_index_*) ──
    "idx_banner": ("\n🧠 TrinaxAI — Document Indexer", "\n🧠 TrinaxAI — Indexador de Documentos"),
    "idx_dir_not_found": ("❌ Directory not found: {path}", "❌ Directorio no encontrado: {path}"),
    "idx_lock_wait": ("🔒 Waiting for exclusive index lock...", "🔒 Esperando turno exclusivo del índice..."),
    "idx_restored_generation": (
        "🛟 Previous generation restored after an interrupted indexing run.",
        "🛟 Se restauró la generación anterior tras una indexación interrumpida.",
    ),
    "idx_confirmed_generation": (
        "🧹 A previously published generation was confirmed and its transaction cleaned up.",
        "🧹 Se confirmó una generación ya publicada y se limpió su transacción.",
    ),
    "idx_scanning": ("📂 Scanning: {path}", "📂 Recorriendo: {path}"),
    "idx_candidates": ("   └─ {count} candidate files", "   └─ {count} archivos candidatos"),
    "idx_embeddings_batch": ("🔨 Embeddings batch {done}/{total}...", "🔨 Embeddings lote {done}/{total}..."),
    "idx_read_error": (
        "   ⚠️  Error reading {name}, will retry: {error}",
        "   ⚠️  Error leyendo {name}, se reintentará: {error}",
    ),
    "idx_no_text": (
        "   ⚠️  {name} has no text to index (empty, or a scan that needs OCR); checked again on the next run",
        "   ⚠️  {name} no tiene texto que indexar (vacío, o un escaneo que necesita OCR); se revisa en la próxima ejecución",
    ),
    "idx_ast_failed": (
        "   ⚠️  AST failed on {name} ({language}): {error} — falling back to text splitting",
        "   ⚠️  AST falló en {name} ({language}): {error} — troceo por texto",
    ),
    "idx_split_summary": (
        "   └─ {code} via AST, {prose} via text ({fallback} with fallback) → {chunks} chunks",
        "   └─ {code} por AST, {prose} por texto ({fallback} con fallback) → {chunks} chunks",
    ),
    "idx_batch_loaded": (
        "   📦 Batch {batch}: {documents} documents, {files} files",
        "   📦 Lote {batch}: {documents} documentos, {files} archivos",
    ),
    "idx_split_error": (
        "   ⚠️  Error splitting {name}, will retry: {error}",
        "   ⚠️  Error troceando {name}, se reintentará: {error}",
    ),
    "idx_up_to_date": (
        "\n✅ Everything up to date — nothing to index.",
        "\n✅ Todo al día — no hay cambios que indexar.",
    ),
    "idx_incremental": (
        "\n🔄 Incremental: {new} new, {changed} modified, {deleted} removed",
        "\n🔄 Incremental: {new} nuevos, {changed} modificados, {deleted} eliminados",
    ),
    "idx_loading_existing": ("📥 Loading existing index...", "📥 Cargando índice existente..."),
    "idx_stale_removed": ("   🗑️  {count} stale chunks removed", "   🗑️  {count} chunks obsoletos eliminados"),
    "idx_kept_state": (
        "   ⚠️  {count} files kept their previous state and will be retried",
        "   ⚠️  {count} archivos conservaron su estado anterior y se reintentarán",
    ),
    "idx_publishing": (
        "💾 Publishing atomic index generation...",
        "💾 Publicando generación atómica del índice...",
    ),
    "idx_manifest_recovery": (
        "\n🛟 Existing index without a valid manifest — safe recovery",
        "\n🛟 Índice existente sin manifiesto válido — recuperación segura",
    ),
    "idx_publishing_recovered": (
        "💾 Publishing recovered index generation...",
        "💾 Publicando generación recuperada del índice...",
    ),
    "idx_retry_count": (
        "   ⚠️  {count} files were kept and will be retried",
        "   ⚠️  {count} archivos se conservaron y se reintentarán",
    ),
    "idx_first_run": ("\n🆕 Full index (first run)", "\n🆕 Indexado completo (primera vez)"),
    "idx_no_documents": ("❌ No documents found to index.", "❌ No se encontraron documentos para indexar."),
    "idx_chunking": (
        "✂️  Splitting (language-aware chunking)...",
        "✂️  Troceando (chunking consciente del lenguaje)...",
    ),
    "idx_no_chunks": ("❌ Could not generate chunks to index.", "❌ No se pudieron generar chunks para indexar."),
    "idx_publishing_first": (
        "💾 Publishing first atomic index generation...",
        "💾 Publicando primera generación atómica del índice...",
    ),
    "idx_not_marked": (
        "   ⚠️  {count} files were not marked and will be retried",
        "   ⚠️  {count} archivos no se marcaron y se reintentarán",
    ),
    "idx_completed": ("\n✅ Indexing completed", "\n✅ Indexado completado"),
    "idx_collection_line": ("📚 Collection: {name} ({id})", "📚 Colección: {name} ({id})"),
    "idx_source_line": ("🗂️  Source: {project} ({id})", "🗂️  Fuente: {project} ({id})"),
    "idx_files_in_index": ("📦 {path}  ·  {count} files in the index", "📦 {path}  ·  {count} archivos en el índice"),
    "idx_error": ("❌ {error}", "❌ {error}"),
    "idx_publish_failed": (
        "❌ Could not publish/recover the index: {error}",
        "❌ No se pudo publicar/recuperar el índice: {error}",
    ),
    "idx_chunking_changes": ("✂️  Splitting changes...", "✂️  Troceando cambios..."),
    "idx_files_found_progress": ("   📂 {count} files found...", "   📂 {count} archivos encontrados..."),
    "idx_files_found_total": ("   📂 {count} files found in total", "   📂 {count} archivos encontrados en total"),
    "idx_skipped_big_file": (
        "      - {name} ({size} MB; limit {limit} MB)",
        "      - {name} ({size} MB; límite {limit} MB)",
    ),
    "idx_skipped_big_more": ("      ... and {count} more", "      ... y {count} más"),
    "idx_skipped_big": (
        "   ⏭️  {count} files skipped by size (above the configured limit for their file type)",
        "   ⏭️  {count} archivos omitidos por tamaño (sobre el límite configurado para su tipo de archivo)",
    ),
    # ── Full-screen Textual TUI ──
    "tui_assistant": ("TrinaxAI", "TrinaxAI"),
    "tui_profile_chat": ("chat", "chat"),
    "tui_profile_agent": ("agent", "agente"),
    "tui_mode_default": ("default", "default"),
    "tui_mode_accept_edits": ("accept-edits", "aceptar-ediciones"),
    "tui_mode_plan": ("plan", "plan"),
    "tui_mode_yolo": ("YOLO", "YOLO"),
    "tui_mode_auto": ("auto", "auto"),
    "tui_composer_placeholder": (
        "Ask TrinaxAI… (/ commands · @ files · Shift+Enter newline · Enter send)",
        "Pregunta a TrinaxAI… (/ comandos · @ archivos · Shift+Enter nueva línea · Enter enviar)",
    ),
    "tui_status_ready": ("ready", "listo"),
    "tui_status_streaming": ("streaming…", "generando…"),
    "tui_status_running": ("working…", "trabajando…"),
    "tui_status_cancelled": ("cancelled", "cancelado"),
    "tui_status_hints": (
        "Shift+Tab mode · / cmds · @ files · Ctrl+R resume · Ctrl+L clear · F1 help",
        "Shift+Tab modo · / cmds · @ archivos · Ctrl+R retomar · Ctrl+L limpiar · F1 ayuda",
    ),
    "tui_status_sandbox": ("sandbox: {state}", "sandbox: {state}"),
    "tui_status_net": ("net: {state}", "red: {state}"),
    "tui_status_on": ("on", "sí"),
    "tui_status_off": ("off", "no"),
    "tui_ctrl_c_again": (
        "Press Ctrl+C again to exit, or type /exit.",
        "Pulsa Ctrl+C otra vez para salir, o escribe /exit.",
    ),
    "tui_mode_changed": ("Permission mode: {mode}", "Modo de permisos: {mode}"),
    "tui_turn_cancelled": (
        "Turn cancelled and rolled back.",
        "Turno cancelado y revertido.",
    ),
    "tui_welcome_chat": (
        "TrinaxAI unified chat. Type directly, use / for commands or @ to attach workspace files.",
        "Chat unificado de TrinaxAI. Escribe directamente, usa / para comandos o @ para adjuntar archivos.",
    ),
    "tui_welcome_agent": (
        "TrinaxAI coding agent. Reads, edits and runs code with explicit approvals. Shift+Tab cycles permission mode.",
        "Agente de código de TrinaxAI. Lee, edita y ejecuta código con aprobación explícita. Shift+Tab cambia el modo.",
    ),
    "tui_resumed_notice": (
        "Resumed session '{name}' ({count} messages).",
        "Sesión '{name}' retomada ({count} mensajes).",
    ),
    "tui_tool_running": ("running…", "ejecutando…"),
    "tui_tool_expand_hint": ("Click or press Enter to expand details", "Haz clic o pulsa Enter para expandir"),
    "tui_approval_allow_once": ("Allow once (y)", "Permitir una vez (y)"),
    "tui_approval_allow_session": ("Allow for session (a)", "Permitir en esta sesión (a)"),
    "tui_approval_reject": ("Reject (n)", "Rechazar (n)"),
    "tui_approval_kind": ("Risk / kind: {kind}", "Riesgo / tipo: {kind}"),
    "tui_approval_hint": (
        "y allow once · a allow session · n or Esc reject",
        "y permitir una vez · a permitir sesión · n o Esc rechazar",
    ),
    "tui_approval_hint_once": (
        "y allow once · n or Esc reject",
        "y permitir una vez · n o Esc rechazar",
    ),
    "tui_help_title": ("TrinaxAI TUI Help", "Ayuda de la TUI de TrinaxAI"),
    "tui_help_shortcuts": (
        "Enter          Send message\n"
        "Shift+Enter    New line (or Ctrl+J)\n"
        "Up / Down      Input history\n"
        "Shift+Tab      Cycle permission mode\n"
        "/              Slash command palette\n"
        "@              Workspace file completion\n"
        "Ctrl+R         Resume a saved session\n"
        "Ctrl+L         Clear transcript\n"
        "Esc / Ctrl+C   Cancel running turn (Ctrl+C twice quits)\n"
        "F1 / ?         Toggle this help",
        "Enter          Enviar mensaje\n"
        "Shift+Enter    Nueva línea (o Ctrl+J)\n"
        "Arriba / Abajo Historial de entrada\n"
        "Shift+Tab      Cambiar modo de permisos\n"
        "/              Paleta de comandos slash\n"
        "@              Autocompletar archivos del workspace\n"
        "Ctrl+R         Retomar una sesión guardada\n"
        "Ctrl+L         Limpiar la conversación\n"
        "Esc / Ctrl+C   Cancelar turno activo (Ctrl+C dos veces sale)\n"
        "F1 / ?         Mostrar u ocultar esta ayuda",
    ),
    "tui_help_close": ("Press Esc or Enter to close", "Pulsa Esc o Enter para cerrar"),
    "tui_resume_title": ("Resume a saved session", "Retomar una sesión guardada"),
    "tui_resume_empty": ("No saved sessions found.", "No se encontraron sesiones guardadas."),
    "tui_resume_hint": (
        "Enter load session · Esc cancel",
        "Enter cargar sesión · Esc cancelar",
    ),
    "tui_resume_turns": ("{turns} turns", "{turns} turnos"),
}


def normalize_lang(value: str | None) -> str:
    return "es" if str(value or "").lower().replace("_", "-").startswith("es") else "en"


def detect_lang() -> str:
    for value in (os.getenv("TRINAXAI_LANG"), os.getenv("LC_ALL"), os.getenv("LC_MESSAGES"), os.getenv("LANG")):
        if value:
            return normalize_lang(value)
    return "en"


def resolve_lang(explicit: str | None = None, configured: str | None = None) -> str:
    return normalize_lang(explicit or configured or detect_lang())


def text(key: str, lang: str = "en", **values: Any) -> str:
    pair = MESSAGES.get(key)
    if pair is None:
        return key
    result = pair[1 if normalize_lang(lang) == "es" else 0]
    return result.format(**values)


_ACTION_VERBS = {
    "list": "listar",
    "add": "añadir",
    "forget": "olvidar",
    "refresh": "actualizar",
    "summary": "resumen",
    "create": "crear",
    "use": "usar",
    "delete": "eliminar",
    "start": "iniciar",
    "stop": "detener",
    "status": "estado",
    "revoke": "revocar",
    "set": "configurar",
    "list-collections": "listar colecciones",
    "list-files": "listar archivos",
    "show-chunks": "mostrar chunks",
}


def translate(message: Any, lang: str = "en") -> Any:
    if not isinstance(message, str):
        return message
    normalized = message.strip()
    for _key, pair in MESSAGES.items():
        if normalized == pair[0]:
            return pair[1] if normalize_lang(lang) == "es" else pair[0]
    if normalize_lang(lang) != "es":
        return message
    status_translated = re.sub(
        r"=(running|stopped)\b",
        lambda match: "=" + ("activo" if match.group(1) == "running" else "detenido"),
        normalized,
    )
    if status_translated != normalized:
        return status_translated
    patterns: tuple[tuple[str, str], ...] = (
        (r"^No files in collection '(.+)'\.$", r"No hay archivos en la colección '\1'."),
        (
            r"^Collection name '(.+)' is ambiguous; use --collection-id\.$",
            r"El nombre de colección '\1' es ambiguo; usa --collection-id.",
        ),
        (
            r"^Collection name '(.+)' is not found; use --collection-id\.$",
            r"No se encontró el nombre de colección '\1'; usa --collection-id.",
        ),
        (r"^Files in '(.+)' \((.+)\)$", r"Archivos en '\1' (\2)"),
        (r"^The model '(.+)' is not installed\.$", r"El modelo '\1' no está instalado."),
        (r"^The collection '(.+)' does not exist\.$", r"La colección '\1' no existe."),
        (r"^See your collections with: (.+)$", r"Consulta tus colecciones con: \1"),
        (r"^Install it with: (.+)$", r"Instálalo con: \1"),
        (r"^Sources: (.+)$", r"Fuentes: \1"),
        (r"^UNSANDBOXED opt-in via (.+)$", r"SIN SANDBOX por activación explícita con \1"),
        (r"^cannot determine: (.+)$", r"no se pudo determinar: \1"),
        (r"^See which models are installed with: (.+)$", r"Mira qué modelos hay instalados con: \1"),
        (r"^#(.+) score=(.+)$", r"#\1 puntuación=\2"),
        (r"^Memories \((.+)\)$", r"Memorias (\1)"),
        (r"^Host: (.+)$", r"Anfitrión: \1"),
        (r"^LAN addresses: (.+)$", r"Direcciones LAN: \1"),
        (r"^LAN trust CA for phones: (.+)$", r"CA de confianza LAN para teléfonos: \1"),
        (r"^LAN certificate for phones: (.+)$", r"Certificado LAN para teléfonos: \1"),
        (
            r"^Install this CA only on devices you control; never share the private key\.$",
            "Instala esta CA solo en dispositivos que controles; nunca compartas la clave privada.",
        ),
        (
            r"^Import this certificate only on devices you control; never share the private key\.$",
            "Importa este certificado solo en dispositivos que controles; nunca compartas la clave privada.",
        ),
        (r"^Researching \(depth=(.+)\)\.\.\.$", r"Investigando (profundidad=\1)..."),
        (r"^Passes: (.+) · Model: (.+)$", r"Pasadas: \1 | Modelo: \2"),
        (r"^passes: (.+) \| model: (.+)( \| web: (.+))?$", r"pasadas: \1 | modelo: \2\4"),
        (r"^(.+) source\(s\):$", r"Fuentes: \1"),
        (
            r"^Cannot locate the TrinaxAI installation\. Set TRINAXAI_HOME or run the installer again\.$",
            "No se encuentra la instalación de TrinaxAI. Define TRINAXAI_HOME o ejecuta de nuevo el instalador.",
        ),
        (
            r"^Cannot locate the TrinaxAI installation\. Set TRINAXAI_HOME or run this command there\.$",
            "No se encuentra la instalación de TrinaxAI. Define TRINAXAI_HOME o ejecuta este comando allí.",
        ),
        (
            r"^Timed out while running service action: (.+)$",
            r"Se agotó el tiempo al ejecutar la acción del servicio: \1",
        ),
        (r"^service action failed: (.+)$", r"Falló la acción del servicio: \1"),
        (
            r"^MCP server integration is planned and is not configured in this release\.$",
            "La integración con el servidor MCP está prevista, pero no está configurada en esta versión.",
        ),
        (
            r"^Use the TrinaxAI HTTP API or CLI commands directly for now\.$",
            "Por ahora, usa directamente la API HTTP o los comandos de la CLI de TrinaxAI.",
        ),
        (
            r"^Stop all TrinaxAI services including the PWA\?$",
            "¿Detener todos los servicios de TrinaxAI, incluida la PWA?",
        ),
        (r"^Stop AI services\?$", "¿Detener los servicios de IA?"),
        (
            r"^Stopping all TrinaxAI services including the PWA\.\.\.$",
            "Deteniendo todos los servicios de TrinaxAI, incluida la PWA...",
        ),
        (r"^Stopping AI services\.\.\.$", "Deteniendo los servicios de IA..."),
        (r"^Stop (.+)\?$", r"¿Detener \1?"),
        (r"^Restart TrinaxAI AI services\?$", "¿Reiniciar los servicios de IA de TrinaxAI?"),
        (r"^Command '(.+)'$", r"Comando '\1'"),
        (
            r"^command '(.+)' not yet implemented \(no run\(\) function\)\.$",
            r"el comando '\1' aún no está implementado (no hay función run()).",
        ),
        (
            r"^TrinaxAI could not complete '(.+)'\. Other commands remain available; try again or use --verbose\.$",
            r"TrinaxAI no pudo completar '\1'. Los demás comandos siguen disponibles; inténtalo de nuevo o usa --verbose.",
        ),
        (r"^CA file not found: (.+)$", r"No se encuentra el archivo CA: \1"),
        (
            r"^api\.verify_tls=false is not supported; use --ca-file or TRINAXAI_CA_FILE$",
            "api.verify_tls=false no es compatible; usa --ca-file o TRINAXAI_CA_FILE",
        ),
        (r"^Run (update|uninstall)(\.sh|\.ps1)$", r"Ejecutar \1\2"),
        (
            r"^Copied (.+) note\(s\) from '(.+)' into collection '(.+)' \(skipped: (.+)\)\.$",
            r"Se copiaron \1 nota(s) de '\2' a la colección '\3' (omitidas: \4).",
        ),
        (
            r"^Run `trinaxai index (.+)` to build the index\.$",
            r"Ejecuta `trinaxai index \1` para construir el índice.",
        ),
        (
            r"^A device id is required\. Run 'trinaxai pair list' to see them\.$",
            r"Falta el id del dispositivo. Ejecuta 'trinaxai pair list' para verlos.",
        ),
        (r"^No options available for (.+)\.$", r"No hay opciones disponibles para \1."),
        (r"^Invalid selection: (.+)$", r"Selección inválida: \1"),
        (
            r"^argument (.+): invalid choice: '(.+)' \(choose from (.+)\)$",
            r"argumento \1: opción inválida: '\2' (opciones: \3)",
        ),
        (r"^argument (.+): invalid int value: '(.+)'$", r"argumento \1: valor entero inválido: '\2'"),
        (r"^argument (.+): expected one argument$", r"argumento \1: falta un valor"),
        (r"^the following arguments are required: (.+)$", r"faltan los siguientes argumentos: \1"),
        (r"^unrecognized arguments: (.+)$", r"argumentos no reconocidos: \1"),
        (r"^Not a directory: (.+)$", r"No es una carpeta: \1"),
        (
            r"^Cannot locate index\.py\. Run from the TrinaxAI project root\.$",
            "No se encuentra index.py. Ejecuta el comando desde la raíz de TrinaxAI.",
        ),
        (r"^Indexer exited with code (.+)\.$", r"El indexador terminó con el código \1."),
        (r"^Watching (.+) path\(s\) - (.+) events$", r"Vigilando \1 ruta(s) - \2 eventos"),
        (r"^Last watcher error: (.+)$", r"Último error del watcher: \1"),
        (r"^Model is not installed or is not chat-capable: (.+)$", r"El modelo no está instalado o no admite chat: \1"),
        (r"^Mode must be 'ollama', 'general', or 'rag'\.$", "El modo debe ser 'ollama', 'general' o 'rag'."),
        (r"^General / Ollama \(isolated, no indexed context\)$", "General / Ollama (aislado, sin contexto indexado)"),
        (r"^RAG \(uses one PWA collection\)$", "RAG (usa una colección PWA)"),
        (
            r"^Agent auto-approve ENABLED — dangerous actions run without asking\.$",
            "Aprobación automática del agente ACTIVADA - las acciones peligrosas se ejecutan sin preguntar.",
        ),
        (
            r"^Agent auto-approve disabled — actions ask for confirmation\.$",
            "Aprobación automática del agente desactivada - las acciones pedirán confirmación.",
        ),
        (r"^Searching the web\.\.\.$", "Buscando en la web..."),
        (r"^cd: too many arguments$", "cd: demasiados argumentos"),
        (r"^cd: not a directory: (.+)$", r"cd: no es una carpeta: \1"),
        (r"^bye\.$", "adiós."),
        (
            r"^Make sure the TrinaxAI RAG service is running\.$",
            "Asegúrate de que el servicio RAG de TrinaxAI esté activo.",
        ),
        (
            r"^No PWA collections exist yet\. Create or index one first\.$",
            "Todavía no hay colecciones de la PWA. Crea o indexa una primero.",
        ),
        (r"^RAG enabled with collection: (.+) \| Model: (.+)$", r"RAG activado con la colección: \1 | Modelo: \2"),
        (r"^General chat pinned \| Model: (.+)$", r"Chat general fijado | Modelo: \1"),
        (
            r"^Automatic mode routing enabled\. TrinaxAI picks the best mode per turn\.$",
            "Routing automático activado. TrinaxAI elige el mejor modo en cada turno.",
        ),
        (
            r"^Agent mode pinned \| Workspace: (.+) \| auto-approve ON$",
            r"Modo agente fijado | Workspace: \1 | aprobación automática ACTIVA",
        ),
        (
            r"^Agent mode pinned \| Workspace: (.+) \| confirm each action$",
            r"Modo agente fijado | Workspace: \1 | confirmar cada acción",
        ),
        (r"^Agent mode pinned \| Workspace: (.+) \| (.+)$", r"Modo agente fijado | Workspace: \1 | \2"),
        (r"^AI boot preference: on$", "Preferencia de arranque de la IA: activada"),
        (r"^AI boot preference: off$", "Preferencia de arranque de la IA: desactivada"),
        (r"^Web-search mode pinned\.$", "Modo de búsqueda web fijado."),
        (r"^Deep-research mode pinned\.$", "Modo de investigación profunda fijado."),
        (r"^Agent workspace set to: (.+)$", r"Workspace del agente: \1"),
        (
            r"^Provide one memory id; the positional id and --memory-id disagree\.$",
            "Indica un solo ID de memoria; el ID posicional y --memory-id no coinciden.",
        ),
        (r"^Ambiguous id prefix; matches: (.+)$", r"El prefijo del ID es ambiguo; coincidencias: \1"),
        (r"^Refreshed summary \((.+) memories\)\.$", r"Resumen actualizado (\1 memorias)."),
        (r"^File path required \(use --file\)\.$", "Indica la ruta del archivo (usa --file)."),
        (r"^Unknown subcommand: (.+)$", r"Subcomando desconocido: \1"),
        (r"^Total: (.+)$", r"Total: \1"),
        (r"^Session '(.+)' is empty\.$", r"La sesión '\1' está vacía."),
        (
            r"^No private LAN address was detected\. Connect the host to Wi-Fi or Ethernet and try again\.$",
            "No se detectó una dirección LAN privada. Conecta el anfitrión a Wi-Fi o Ethernet e inténtalo de nuevo.",
        ),
        (
            r"^Use 'trinaxai network refresh' after changing Wi-Fi or router\.$",
            "Usa 'trinaxai network refresh' después de cambiar de Wi-Fi o router.",
        ),
        (
            r"^Current network added and local HTTPS certificate renewed\.$",
            "Se añadió la red actual y se renovó el certificado HTTPS local.",
        ),
        (
            r"^Restart TrinaxAI before opening the new address\.$",
            "Reinicia TrinaxAI antes de abrir la nueva dirección.",
        ),
        (
            r"^Administrator approval is required once to restart the HTTPS services\.$",
            "Se requiere aprobación de administrador una vez para reiniciar los servicios HTTPS.",
        ),
        (
            r"^Configuration is ready\. Restart the PWA and RAG services to activate it\.$",
            "La configuración está lista. Reinicia los servicios PWA y RAG para activarla.",
        ),
        (
            r"^Installation is incomplete: (.+) was not found in (.+)\.$",
            r"La instalación está incompleta: no se encontró \1 en \2.",
        ),
        (
            r"^Interrupted; stopped (.+) and its child processes\.$",
            r"Interrumpido; se detuvieron \1 y sus procesos secundarios.",
        ),
        (r"^expected=(.+), actual=unavailable$", r"esperado=\1, actual=no disponible"),
        (r"^expected=(.+), actual=(.+)$", r"esperado=\1, actual=\2"),
        (r"^(.+); run: trinaxai start$", r"\1; ejecuta: trinaxai start"),
        (r"^run: trinaxai index \.?$", "ejecuta: trinaxai index ."),
        (r"^messages=(.+) tokens=(.+)$", r"mensajes=\1 tokens=\2"),
        (r"^Provide either --collection-id or --name, not both\.$", "Indica --collection-id o --name, no ambos."),
        (
            r"^Delete collection '(.+)' and its indexed files\?$",
            r"¿Eliminar la colección '\1' y sus archivos indexados?",
        ),
        (r"^Allow (.+)\? \(will create/overwrite a file\)$", r"¿Permitir \1? (creará o sobrescribirá un archivo)"),
        (r"^Allow (.+)\? \(will modify a file\)$", r"¿Permitir \1? (modificará un archivo)"),
        (r"^Allow (.+)\? \(will run a shell command\)$", r"¿Permitir \1? (ejecutará un comando de shell)"),
        (
            r"^Allow (.+)\? \(will run a side-effecting action\)$",
            r"¿Permitir \1? (ejecutará una acción con efectos secundarios)",
        ),
        (r"^AI boot preference: on$", "Preferencia de inicio de IA: activada"),
        (r"^AI boot preference: off$", "Preferencia de inicio de IA: desactivada"),
        (r"^Unknown action: (.+)$", r"Acción desconocida: \1"),
        (r"^Unknown pair action: (.+)$", r"Acción de pairing desconocida: \1"),
        (r"^One-time pairing code: (.+)$", r"Código de pairing de un solo uso: \1"),
        (r"^Expires at Unix time (.+)$", r"Expira en el tiempo Unix \1"),
        (r"^Revoked (.+)\.$", r"Revocado: \1."),
        (r"^Updated (.+): (.+)\.$", r"Permisos actualizados para \1: \2."),
        (
            r"^Elevated permissions granted: (.+)\. This device can change this host\.$",
            r"Permisos elevados concedidos: \1. Este dispositivo puede modificar este equipo.",
        ),
        (r"^Collection '(.+)' does not exist\.$", r"La colección '\1' no existe."),
        (r"^Created '(.+)' \((.+)\)$", r"Creado '\1' (\2)"),
        (r"^Deleted '(.+)' \(nodes removed: (.+)\)$", r"Eliminado '\1' (nodos eliminados: \2)"),
        (r"^Active collection set to '(.+)' \(saved to (.+)\)\.$", r"Colección activa: '\1' (guardada en \2)."),
        (r"^Added memory (.+)$", r"Memoria añadida \1"),
        (r"^No memory matches prefix '(.+)'\.$", r"Ninguna memoria coincide con el prefijo '\1'."),
        (r"^Exported (.+) record\(s\) -> (.+)$", r"Exportados \1 registro(s) -> \2"),
        (r"^Exported (.+) record\(s\) → (.+)$", r"Exportados \1 registro(s) -> \2"),
        (r"^Current directory: (.+)$", r"Directorio actual: \1"),
        (r"^Stopping (.+)\.\.\.$", r"Deteniendo \1..."),
        (
            r"^Session: (.+) \| Mode: auto \| Type /help for commands\.$",
            r"Sesión: \1 | Modo: auto | Escribe /help para ver los comandos.",
        ),
        (r"^No memories stored yet\.$", "Todavía no hay memorias guardadas."),
        (
            r"^No collections yet\. Index a folder with /index PATH\.$",
            "Todavía no hay colecciones. Indexa una carpeta con /index PATH.",
        ),
        (r"^Watcher: (.+) \| watching: (.+)$", r"Watcher: \1 | vigilando: \2"),
        (r"^Indexer: (.+) \| queued: (.+)$", r"Indexador: \1 | en cola: \2"),
        (r"^Passes: (.+) \| Model: (.+)$", r"Pasadas: \1 | Modelo: \2"),
        (r"^Run ([A-Za-z0-9_.-]+\.(?:sh|ps1))$", r"Ejecutar \1"),
        (r"^workspace does not exist or is not a directory: (.+)$", r"el workspace no existe o no es una carpeta: \1"),
        (
            r"^Indexing (.+) into collection '(.+)' \(append=(.+)\)\.\.\.$",
            r"Indexando \1 en la colección '\2' (append=\3)...",
        ),
        (r"^Saved session: (.+)$", r"Sesión guardada: \1"),
        (r"^Collection not found: (.+)$", r"Colección no encontrada: \1"),
        (
            r"^Thinking preference changed for this session but could not be saved: (.+)$",
            r"La preferencia de razonamiento cambió en esta sesión, pero no se pudo guardar: \1",
        ),
        (
            r"^Unsupported export format\. Choose one of: (.+)\.$",
            r"Formato de exportación no compatible. Elige uno de: \1.",
        ),
        (r"^Invalid output path: (.+)$", r"Ruta de salida inválida: \1"),
        (r"^file: (.+)$", r"archivo: \1"),
        (r"^Analyze attached file: (.+)$", r"Analizar archivo adjunto: \1"),
        (r"^Load session '(.+)'$", r"Cargar sesión '\1'"),
        (r"^Write '(.+)'$", r"Escribir '\1'"),
        (
            r"^Agent workspace: (.+) \| model: (.+)\s+\(yolo: auto-approve\)$",
            r"Workspace del agente: \1 | modelo: \2 (yolo: aprobación automática)",
        ),
        (r"^Agent workspace: (.+) \| model: (.+)$", r"Workspace del agente: \1 | modelo: \2"),
        (
            r"^Model: (.+) \| Mode: (.+) \| isolated general chat$",
            r"Modelo: \1 | Modo: \2 | chat general aislado",
        ),
        (
            r"^Model: (.+) \| Mode: (.+) \| RAG collection: (.+)$",
            r"Modelo: \1 | Modo: \2 | Colección RAG: \3",
        ),
        (
            r"^(.+) could not be completed\. Try again; other commands remain available\.$",
            r"\1 no se pudo completar. Inténtalo de nuevo; los demás comandos siguen disponibles.",
        ),
        (
            r"^Malformed config at (.+): (.+); using defaults$",
            r"Configuración inválida en \1: \2; se usarán los valores predeterminados",
        ),
        (
            r"^warning: skipping malformed session line in (.+): (.+)$",
            r"aviso: se omite una línea de sesión con formato inválido en \1: \2",
        ),
        # ── service_manager.py output surfaced by `trinaxai start|stop|status` ──
        (r"^(.+): running (.+)$", r"\1: activo \2"),
        (r"^(.+): running$", r"\1: activo"),
        (r"^(.+): stopped (.+)$", r"\1: detenido \2"),
        (r"^(.+): stopped$", r"\1: detenido"),
        (r"^(.+): failed: (.+)$", r"\1: falló: \2"),
        (r"^(.+): not found$", r"\1: no encontrado"),
        (r"^started via systemd \((.+)\)$", r"iniciado vía systemd (\1)"),
        (r"^active \(systemd: (.+)\)$", r"activo (systemd: \1)"),
        (r"^loaded (.+)$", r"cargado \1"),
        (r"^pid (.+) \((.+)\)$", r"pid \1 (\2)"),
        (r"^process list unavailable$", "lista de procesos no disponible"),
        (r"^stopped matching processes$", "procesos coincidentes detenidos"),
        (r"^started directly \(pid (.+)\)$", r"iniciado directamente (pid \1)"),
        (r"^failed: (.+)$", r"falló: \1"),
        (r"^privileged wrapper failed: (.+)$", r"falló el wrapper con privilegios: \1"),
        (r"^already running$", "ya está activo"),
        (r"^already stopped$", "ya está detenido"),
        (r"^not running$", "no está activo"),
        (r"^listening on (.+)$", r"escuchando en \1"),
        (
            r"^TrinaxAI supervisor watching services every (.+)s$",
            r"Supervisor de TrinaxAI vigilando los servicios cada \1s",
        ),
        (r"^\[lifecycle\] startup requested$", "[lifecycle] inicio solicitado"),
        (r"^\[lifecycle\] startup failed$", "[lifecycle] falló el inicio"),
        (r"^\[lifecycle\] system running$", "[lifecycle] sistema en ejecución"),
        (r"^\[lifecycle\] shutdown requested by local user$", "[lifecycle] apagado solicitado por el usuario local"),
        (
            r"^\[lifecycle\] recovery server requested on loopback$",
            "[lifecycle] servidor de recuperación solicitado en loopback",
        ),
        (r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] restarted (.+)$", r"[\1] reiniciado \2"),
    )
    action_label = re.match(r"^(Browse|Collections|Memory|Watch|Pair|Import) (.+)$", normalized)
    if action_label:
        noun = {
            "Browse": "Explorar",
            "Collections": "Colecciones",
            "Memory": "Memoria",
            "Watch": "Vigilar",
            "Pair": "Emparejar",
            "Import": "Importar",
        }[action_label.group(1)]
        return f"{noun} {_ACTION_VERBS.get(action_label.group(2), action_label.group(2))}"
    for pattern, replacement in patterns:
        matched = re.match(pattern, normalized)
        if matched:
            return re.sub(pattern, replacement, normalized)
    return message


def help_text(value: str, lang: str = "en") -> str:
    """Translate stable argparse prose while preserving flags and commands."""
    if normalize_lang(lang) != "es":
        return re.sub(r"(?m)^\s*mcp\s+==SUPPRESS==\s*$\n?", "", value)
    replacements = {
        "usage:": "uso:",
        "positional arguments:": "argumentos posicionales:",
        "optional arguments:": "argumentos opcionales:",
        "options:": "opciones:",
        "COMMAND": "COMANDO",
        "ACTION": "ACCIÓN",
        "TrinaxAI CLI - local-first terminal assistant.": "CLI de TrinaxAI - asistente de terminal local-first.",
        "The default command opens a unified REPL that auto-routes between chat, web search, deep research, the private local coding agent and RAG.": "El comando predeterminado abre un REPL unificado que enruta entre chat, búsqueda web, investigación profunda, agente local privado y RAG.",
        "RAG API base URL (overrides config).": "URL base de la API RAG (sobrescribe la configuración).",
        "CA certificate bundle for verified HTTPS.": "Bundle de certificados CA para HTTPS verificado.",
        "Disable ANSI colour output.": "Desactivar la salida de color ANSI.",
        "Verbose (DEBUG) logging.": "Registro detallado (DEBUG).",
        "Unified REPL (chat | web | research | agent | RAG) or single prompt.": "REPL unificado (chat | web | investigación | agente | RAG) o una sola pregunta.",
        "Attach one local image or text/document file to the prompt.": "Adjuntar una imagen o archivo de texto/documento local a la pregunta.",
        "Chat engine. General uses Ollama without indexed-document context.": "Motor de chat. General usa Ollama sin contexto de documentos indexados.",
        "Allow efficient reasoning on demanding turns.": "Permitir razonamiento eficiente en turnos exigentes.",
        "Disable provider reasoning for this chat.": "Desactivar el razonamiento del proveedor para este chat.",
        "Ask one question and exit.": "Hacer una pregunta y salir.",
        "Analyze one local image or document.": "Analizar una imagen o documento local.",
        "Disable provider reasoning for this request.": "Desactivar el razonamiento del proveedor para esta pregunta.",
        "Run a single task and exit.": "Ejecutar una tarea y salir.",
        "Task to run non-interactively (or pipe it on stdin).": "Tarea a ejecutar sin interacción (o envíala por stdin).",
        "default asks before changes; accept-edits auto-approves file edits; plan blocks changes.": "default pregunta antes de cambiar; accept-edits aprueba las ediciones de archivos; plan bloquea los cambios.",
        "With a task: print only the answer (text) or a JSON result object (json).": "Con una tarea: imprime solo la respuesta (text) o un objeto JSON de resultado (json).",
        "Resume the most recent agent session.": "Retomar la última sesión del agente.",
        "Resume a named agent session.": "Retomar una sesión del agente por nombre.",
        "Use the classic line-based REPL instead of the full-screen TUI.": "Usar el REPL clásico basado en líneas en lugar de la TUI de pantalla completa.",
        "List all collections.": "Listar todas las colecciones.",
        "List files in a collection.": "Listar archivos de una colección.",
        "Show chunks for a file.": "Mostrar chunks de un archivo.",
        "Agentic assistant: read, write and run code in a workspace.": "Asistente con agente: leer, escribir y ejecutar código en un workspace.",
        "Index a folder into the local RAG store.": "Indexar una carpeta en el almacén RAG local.",
        "Browse collections, files and chunks.": "Explorar colecciones, archivos y chunks.",
        "Multi-pass deep research query.": "Consulta de investigación profunda multipaso.",
        "Persist the research turn in a named session for later export.": "Guardar el turno de investigación en una sesión con nombre para exportarlo después.",
        "Allow efficient reasoning during research.": "Permitir razonamiento eficiente durante la investigación.",
        "Disable provider reasoning during research.": "Desactivar el razonamiento del proveedor durante la investigación.",
        "Show local service status.": "Mostrar el estado de los servicios locales.",
        "Start TrinaxAI local services.": "Iniciar los servicios locales de TrinaxAI.",
        "Stop all TrinaxAI services, including the PWA.": "Detener todos los servicios de TrinaxAI, incluida la PWA.",
        "Stop only the AI services and keep the PWA available.": "Detener solo los servicios de IA y mantener la PWA disponible.",
        "Stop all services including the PWA (default; kept for compatibility).": (
            "Detener todos los servicios, incluida la PWA (opción por defecto; mantenida por compatibilidad)."
        ),
        "Keep the local loopback recovery page running after stopping.": (
            "Mantener activa la página local de recuperación tras detener los servicios."
        ),
        "Stop AI services and keep them off after reboot.": "Detener los servicios de IA y mantenerlos apagados tras reiniciar.",
        "Also stop the PWA frontend.": "Detener también el frontend PWA.",
        "Restart TrinaxAI local services.": "Reiniciar los servicios locales de TrinaxAI.",
        "Show, refresh or turn off local-network access.": "Mostrar, renovar o desactivar el acceso de red local.",
        "Renew HTTPS and allow the current LAN.": "Renovar HTTPS y permitir la LAN actual.",
        "Keep TrinaxAI on this computer only (undo allowing other devices).": (
            "Mantener TrinaxAI solo en este equipo (deshacer el acceso desde otros dispositivos)."
        ),
        "Update files without restarting services.": "Actualizar archivos sin reiniciar servicios.",
        "List installed and recommended local models.": "Listar modelos locales instalados y recomendados.",
        "Pair and manage trusted LAN devices.": "Vincular y administrar dispositivos LAN confiables.",
        "Generate a short, one-time pairing code.": "Generar un código de vinculación corto y de un solo uso.",
        "Optional device credential lifetime.": "Duración opcional de la credencial del dispositivo.",
        "PWA origin used in the displayed pairing link.": "Origen de la PWA usado en el enlace de vinculación mostrado.",
        "List paired and revoked devices.": "Listar dispositivos vinculados y revocados.",
        "Revoke one paired device.": "Revocar un dispositivo vinculado.",
        "Show active CLI and environment configuration.": "Mostrar la configuración activa de CLI y entorno.",
        "Run local health checks.": "Ejecutar comprobaciones de salud locales.",
        "Return a non-zero exit code when any critical health check fails.": "Devolver un código distinto de cero si falla una comprobación crítica.",
        "Emit machine-readable JSON instead of a human table.": "Emitir JSON legible por máquinas en lugar de una tabla para personas.",
        "Print TrinaxAI CLI version.": "Mostrar la versión de la CLI de TrinaxAI.",
        "Show TrinaxAI CLI help.": "Mostrar la ayuda de la CLI de TrinaxAI.",
        "Update code, dependencies and the PWA.": "Actualizar código, dependencias y la PWA.",
        "Guided, safe TrinaxAI uninstaller.": "Desinstalador guiado y seguro de TrinaxAI.",
        "Export a saved session.": "Exportar una sesión guardada.",
        "Export format: md, pdf, or Word (docx).": "Formato de exportación: md, pdf o Word (docx).",
        "Import an Obsidian vault into a collection.": "Importar un vault de Obsidian a una colección.",
        "File watcher daemon control.": "Control del daemon de vigilancia de archivos.",
        "Start the watcher.": "Iniciar el watcher.",
        "Stop the watcher.": "Detener el watcher.",
        "Show watcher status.": "Mostrar el estado del watcher.",
        "List memories.": "Listar memorias.",
        "Memory store management.": "Administrar el almacén de memoria.",
        "Collection management.": "Administrar colecciones.",
        "Show the current summary.": "Mostrar el resumen actual.",
        "Add a memory.": "Añadir una memoria.",
        "Forget a memory by id (prefix ok).": "Olvidar una memoria por ID (se acepta prefijo).",
        "Refresh the memory index.": "Actualizar el índice de memoria.",
        "List collections.": "Listar colecciones.",
        "Create a collection.": "Crear una colección.",
        "Delete a collection.": "Eliminar una colección.",
        "Switch the active collection.": "Cambiar la colección activa.",
        "show this help message and exit": "mostrar este mensaje de ayuda y salir",
        "Interface language (en or es).": "Idioma de la interfaz (en o es).",
        "Path to config TOML (overrides $TRINAXAI_CONFIG and XDG search).": "Ruta al TOML de configuración (sobrescribe $TRINAXAI_CONFIG y la búsqueda XDG).",
        "Full TrinaxAI installation directory (overrides auto-discovery).": "Directorio completo de instalación de TrinaxAI (sobrescribe la detección automática).",
        "Run a single prompt and exit.": "Ejecutar una pregunta y salir.",
        "Agent workspace root for /agent turns (default: current dir).": "Raíz del workspace del agente para turnos /agent (por defecto: carpeta actual).",
        "Question to send, or omit it to read UTF-8 text from stdin.": "Pregunta que enviar; omítela para leer texto UTF-8 desde stdin.",
        "Directory the agent operates in (default: current dir).": "Directorio donde opera el agente (por defecto: carpeta actual).",
        "Ollama model to use (default: the tool-calling coder model).": "Modelo Ollama que usar (por defecto: modelo de código con herramientas).",
        "Max tool-use iterations (default: 25).": "Máximo de iteraciones de herramientas (por defecto: 25).",
        "Auto-approve every action without confirmation (dangerous).": "Aprobar automáticamente todas las acciones sin confirmación (peligroso).",
        "Folder to index, for example: trinaxai index .": "Carpeta que indexar, por ejemplo: trinaxai index .",
        "Folder to index (legacy alias).": "Carpeta que indexar (alias heredado).",
        "Collection id.": "ID de colección.",
        "Append-only (don't remove deleted files).": "Solo añadir (no elimina archivos borrados).",
        "Comma-separated scopes granted to the device.": "Scopes concedidos al dispositivo, separados por comas.",
        "Code lifetime in seconds (60-900).": "Duración del código en segundos (60-900).",
        "Skip confirmation.": "Omitir confirmación.",
        "Use safe non-interactive defaults.": "Usar valores seguros no interactivos.",
        "Update configured Ollama models.": "Actualizar los modelos Ollama configurados.",
        "Confirm and use safe defaults.": "Confirmar y usar valores seguros.",
        "Also remove data, models, certs and Ollama.": "También eliminar datos, modelos, certificados y Ollama.",
        "Output file path.": "Ruta del archivo de salida.",
        "Path to the Obsidian vault root.": "Ruta raíz del vault de Obsidian.",
        "Target collection id.": "ID de la colección destino.",
        "Directories to watch.": "Directorios que vigilar.",
        "Restrict to a single collection path.": "Limitar a una sola ruta de colección.",
        "Memory text (else prompted).": "Texto de memoria (si no, se pregunta).",
        "Comma-separated tags.": "Tags separados por comas.",
        "Memory id or prefix.": "ID o prefijo de memoria.",
        "Exact collection name (must be unique).": "Nombre exacto de colección (debe ser único).",
        "Session name. A unique name is created when omitted.": "Nombre de sesión. Se crea uno único si se omite.",
        "Comma-separated collection ids.": "IDs de colección separados por comas.",
        "Filter by source id.": "Filtrar por ID de fuente.",
        "Select a source when file paths are duplicated.": "Selecciona una fuente cuando haya rutas de archivo duplicadas.",
        "Device id shown by 'trinaxai pair list'.": "ID del dispositivo que muestra 'trinaxai pair list'.",
        "Collection name.": "Nombre de colección.",
        "Replace the permissions of one paired device.": "Reemplazar los permisos de un dispositivo vinculado.",
        "Comma-separated permissions: chat, read_private, web, index, agent, modify. "
        "index/agent/modify let that device change the host; system and agent auto-approve stay host-only.": (
            "Permisos separados por comas: chat, read_private, web, index, agent, modify. "
            "index/agent/modify permiten que ese dispositivo cambie el anfitrión; system y la aprobación "
            "automática del agente quedan solo para el anfitrión."
        ),
        "Comma-separated permissions: chat, read_private, web, index, agent, modify.": (
            "Permisos separados por comas: chat, read_private, web, index, agent, modify."
        ),
    }
    for source, target in replacements.items():
        value = value.replace(source, target)
        # argparse may wrap a long help string at a space or right after a hyphen.
        pattern = re.escape(source).replace(r"\ ", r"\s+").replace(r"\-", r"-\s*")
        value = re.sub(pattern, target, value)
    value = re.sub(r"(?m)^\s*mcp\s+==SUPPRESS==\s*$\n?", "", value)
    value = re.sub(
        r"Full TrinaxAI installation directory\s+\(overrides auto-\s*discovery\)\.",
        "Directorio completo de instalación de TrinaxAI (sobrescribe la detección automática).",
        value,
    )
    return value


def slash_help(lang: str = "en") -> str:
    """Return the stable interactive slash-command help in the selected language."""
    english = """Slash commands:
  /help              Show this help
  /exit              Exit chat
  /clear             Clear the in-memory conversation

  Modes (auto-detected each turn, or pin one):
  /chat              General chat (isolated Ollama)
  /agent (task)      Agentic mode: read/write/run code in a workspace
  /web (query)       Web-search-grounded answer
  /research (query)  Multi-pass deep research
  /rag (collection)  Ground answers on an indexed collection
  /general           Alias of /chat
  /auto              Back to automatic mode routing

  Tools & session:
  /model             Select an installed model and Ollama/RAG mode
  /model NAME MODE   Set directly, e.g. /model qwen3.5:4b rag
  /workspace (path)  Set the agent workspace (default: current dir)
  cd PATH            Change the session directory
  /yolo              Toggle agent auto-approve (dangerous)
  /thinking on|off   Enable or disable efficient reasoning
  /index (path)      Index a folder, default: current directory
  /memory            List persistent memories
  /collections       List indexed collections
  /watch             Show the file-watcher status
  /status            Show local service status"""
    spanish = """Comandos slash:
  /help              Mostrar esta ayuda
  /exit              Salir del chat
  /clear             Borrar la conversación en memoria

  Modos (detectados en cada turno o fijados manualmente):
  /chat              Chat general (Ollama aislado)
  /agent (tarea)     Modo agente: leer, escribir y ejecutar código en un workspace
  /web (consulta)    Respuesta fundamentada con búsqueda web
  /research (consulta) Investigación profunda multipaso
  /rag (colección)   Respuestas fundamentadas en una colección indexada
  /general           Alias de /chat
  /auto              Volver al routing automático

  Herramientas y sesión:
  /model             Seleccionar un modelo instalado y el modo Ollama/RAG
  /model NOMBRE MODO Configurar directamente, por ejemplo /model qwen3.5:4b rag
  /workspace (ruta)  Configurar el workspace del agente (por defecto: carpeta actual)
  cd RUTA            Cambiar el directorio de la sesión
  /yolo              Activar o desactivar aprobación automática del agente (peligroso)
  /thinking on|off   Activar o desactivar el razonamiento eficiente
  /index (ruta)      Indexar una carpeta; por defecto, la carpeta actual
  /memory            Listar memorias persistentes
  /collections       Listar colecciones indexadas
  /watch             Mostrar el estado del watcher de archivos
  /status            Mostrar el estado de los servicios locales"""
    return spanish if normalize_lang(lang) == "es" else english


__all__ = ["detect_lang", "help_text", "normalize_lang", "resolve_lang", "slash_help", "text", "translate"]
