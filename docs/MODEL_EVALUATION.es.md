# Arnés de evaluación local de modelos

<p align="center"><sub><a href="MODEL_EVALUATION.md">English</a> · <strong>Español</strong></sub></p>
<p align="center"><sub><a href="https://www.trinaxai.app/">Sitio web</a> · <a href="README.es.md">Documentación</a> · <a href="MODEL_BENCHMARK.es.md">Benchmark de modelos</a> · <a href="../README.es.md">Inicio</a></sub></p>

`scripts/eval_agent_models.py` mide qué tan confiables son los modelos locales de Ollama al funcionar como modelo agente y de chat directo en TrinaxAI. Envía los esquemas reales de herramientas importados directamente desde `trinaxai_agent/tools.py` al endpoint `/api/chat` de Ollama (`stream: false`, `temperature: 0.0`) y puntúa selección de herramienta, validez del esquema de argumentos, seguimiento multiturno, abstención en preguntas directas, precisión de respuestas breves, latencia, tiempo de carga y velocidad de generación (`tokens/s`).

Las mediciones locales aportan evidencia para los perfiles limitados por hardware (`8gb`, `16gb`, `32gb`, `64gb`). Para modelos más grandes que superan la memoria del equipo local, combina estos resultados con benchmarks públicos de código y tool-calling al seleccionar las recomendaciones de los perfiles superiores.

## Requisitos previos

- Una instancia de Ollama en ejecución (por defecto `http://127.0.0.1:11434`).
- Los modelos candidatos descargados localmente (`ollama pull <modelo>`).
- El entorno Python del proyecto (`.venv/bin/python`, que incluye `httpx`).

## Uso

Ejecuta el arnés contra uno o varios modelos de Ollama separados por comas:

```bash
.venv/bin/python scripts/eval_agent_models.py \
  --models qwen3.5:4b,gemma4:e4b \
  --repeat 2 \
  --timeout 120 \
  --out storage/eval_agent_models
```

### Opciones de CLI

| Opción | Valor predeterminado | Descripción |
|---|---|---|
| `--models` | obligatorio | Lista de nombres de modelos de Ollama separados por comas. |
| `--host` | `http://127.0.0.1:11434` (u `OLLAMA_HOST`) | URL base del servidor Ollama. |
| `--tasks` | `scripts/eval_tasks/agent_tasks.json` | Ruta al archivo JSON con el conjunto de tareas. |
| `--repeat` | `2` | Número de repeticiones por tarea y modelo (`>= 1`). |
| `--timeout` | `120.0` | Tiempo límite HTTP por solicitud en segundos (`> 0`). |
| `--out` | `storage/eval_agent_models` | Directorio de salida para `results.json` y `summary.md`. |
| `--think` | `false` | Activa el modo de pensamiento de Ollama (desactivado por defecto para coincidir con `AgentEngine`). |

## Conjunto de tareas incluido

El conjunto incluido en `scripts/eval_tasks/agent_tasks.json` contiene 22 tareas bilingües (inglés y español) que cubren:

- **Todas las herramientas base del agente**: `read_file`, `write_file`, `edit_file`, `list_dir`, `glob`, `grep`, `run_command` y `git`.
- **Flujos multiturno**: tareas de dos pasos `read_file` -> `edit_file` en inglés y español, donde el arnés devuelve un resultado simulado de herramienta con `role: "tool"` y verifica la llamada posterior de edición.
- **Preguntas directas sin herramientas con verificación de respuesta**: 5 preguntas directas (aritmética en inglés y español, explicación en español ante un prompt en español, salida estrictamente JSON y una pregunta breve de concepto API) que comprueban que el modelo evita llamadas innecesarias y respeta el formato solicitado.

Como el arnés importa `DEFAULT_TOOLS` dinámicamente desde `trinaxai_agent/tools.py`, cualquier nueva herramienta registrada en el agente se incluye automáticamente en el payload `tools` enviado a Ollama.

### Formato de tareas personalizadas

Los archivos JSON personalizados pasados a `--tasks` contienen un arreglo `"tasks"`. Cada tarea define el prompt inicial, si espera llamada a herramienta, la herramienta y argumentos esperados o un `answer_check`, y opcionalmente `follow_up_turns`:

```json
{
  "schema_version": 1,
  "tasks": [
    {
      "id": "custom-multi-turn",
      "language": "es",
      "category": "multi_turn",
      "prompt": "Lee `config.py` y cambia `DEBUG = True` por `DEBUG = False`.",
      "expect_tool": true,
      "expected_tool": "read_file",
      "expected_args": { "path": { "contains": "config.py" } },
      "follow_up_turns": [
        {
          "tool_result": "1: DEBUG = True\n",
          "expect_tool": true,
          "expected_tool": "edit_file",
          "expected_args": {
            "path": { "contains": "config.py" },
            "old": { "contains": "DEBUG = True" },
            "new": { "contains": "DEBUG = False" }
          }
        }
      ]
    }
  ]
}
```

## Puntuación y salidas

Cada ejecución genera dos archivos en `--out`:

- `<out>/results.json`: metadatos completos, resumen ordenado por modelo y registros detallados por tarea, repetición y turno (incluyendo llamadas a herramientas, errores de esquema, latencia de reloj, `load_duration` de Ollama y rendimiento `eval_count` / `eval_duration`).
- `<out>/summary.md`: tabla comparativa en Markdown ordenada de mayor a menor por puntuación global.

### Métricas

| Métrica | Definición |
|---|---|
| **Tool-call acc %** | Porcentaje de turnos con herramienta esperada donde se emitió una llamada nativa con el nombre correcto. |
| **Args acc %** | Porcentaje de turnos con herramienta esperada donde coincidió el nombre, los argumentos cumplieron el JSON Schema (claves requeridas, tipos, sin claves desconocidas) y los valores cumplieron las aserciones de la tarea. |
| **No-tool prec %** | Porcentaje de turnos de pregunta directa en los que el modelo no invocó ninguna herramienta. |
| **Answer acc %** | Porcentaje de turnos sin herramienta con verificación de respuesta que superaron tanto la precisión sin herramienta como la comprobación `exact`, `regex` o `json`. |
| **Median latency (s)** | Mediana de segundos de reloj por ejecución de tarea. |
| **Tokens/s** | Mediana de velocidad de generación calculada a partir de `eval_count / (eval_duration / 1e9)` de Ollama. |
| **Overall score** | Puntuación compuesta ponderada: `35%` precisión de herramienta + `35%` precisión de argumentos + `15%` precisión sin herramienta + `15%` precisión de respuesta (renormalizada sobre las categorías activas si un conjunto personalizado omite alguna). |

## Ejecución de pruebas unitarias

Las funciones de puntuación, el flujo multiturno, la ordenación del resumen y el analizador CLI cuentan con pruebas unitarias usando HTTP simulado (`httpx.MockTransport`), sin requerir un servidor Ollama activo:

```bash
.venv/bin/python -m pytest -q tests/test_eval_agent_models.py
```

[English version](MODEL_EVALUATION.md) · [Índice de documentación](README.es.md)
