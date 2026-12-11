#!/usr/bin/env bash
# Static and dry-run checks for the TrinaxAI lifecycle scripts.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/trinaxai-installer-tests.XXXXXX")"
trap 'rm -rf -- "$TMP_DIR"' EXIT

fail() { printf '[FAIL] %s\n' "$1" >&2; exit 1; }
ok() { printf '[OK] %s\n' "$1"; }

while IFS= read -r -d '' script; do
  bash -n "$script" || fail "bash -n failed: ${script#$ROOT/}"
done < <(find "$ROOT" -type f -name '*.sh' -print0)
ok "All shell scripts pass bash -n"

for script in install.ps1 update.ps1 uninstall.ps1; do
  bom=$(od -An -tx1 -N3 "$ROOT/$script" | tr -d '[:space:]')
  [ "$bom" = "efbbbf" ] || fail "$script must be UTF-8 with BOM for Windows PowerShell 5.1"
done
ok "PowerShell scripts are UTF-8 BOM compatible with Windows PowerShell 5.1"

if grep -Fq 'npm run build >/dev/null 2>&1' "$ROOT/install.sh"; then
  fail "macOS frontend build output must not be hidden"
fi
ok "macOS frontend failures remain visible"

for script in install.sh update.sh; do
  grep -Fq 'TRINAXAI_NPM_CACHE' "$ROOT/$script" || fail "npm cache override is missing: $script"
  grep -Fq -- '--cache "$cache_dir"' "$ROOT/$script" || fail "dedicated npm cache is not used: $script"
  grep -Fq 'trinaxai-npm-cache.XXXXXX' "$ROOT/$script" || fail "temporary npm cache fallback is missing: $script"
done
ok "PWA installs isolate npm cache permissions and have a clean-cache fallback"

for script in install.sh update.sh uninstall.sh; do
  grep -Fq 'pause_on_macos_failure' "$ROOT/$script" || fail "macOS failure pause is missing: $script"
done
ok "macOS lifecycle failures remain visible"

if grep -R -Fq 'Invoke-RestMethod -Uri "$base/SHA256SUMS"' \
  "$ROOT"/*.md "$ROOT"/docs/*.md 2>/dev/null; then
  fail "PowerShell checksum examples must read SHA256SUMS line by line"
fi
ok "PowerShell release checksum examples parse manifest lines"

if grep --line-number --fixed-strings 'realpath -m' \
  "$ROOT/install.sh" "$ROOT/update.sh" "$ROOT/uninstall.sh" \
  "$ROOT/install.ps1" "$ROOT/update.ps1" "$ROOT/uninstall.ps1"; then
  fail "GNU-only realpath -m usage found"
fi
ok "No realpath -m usage found"

for script in install.sh update.sh install.ps1 update.ps1; do
  grep -Fq -- '--require-hashes' "$ROOT/$script" || fail "locked dependency hashes are not enforced: $script"
done
ok "Locked dependency installs enforce hashes"

for script in install.sh update.sh install.ps1 update.ps1; do
  grep -Fq 'requirements-voice.lock' "$ROOT/$script" || fail "voice dependencies are not installed by default: $script"
done
grep -Eq '^faster-whisper==' "$ROOT/requirements-voice.lock" || fail "requirements-voice.lock does not pin faster-whisper"
if grep -Eq '^[a-z0-9._-]+==' "$ROOT/requirements-voice.lock" && awk '/^[a-z0-9._-]+==/ { if (pending) exit 1; pending = 1 } /--hash=sha256:/ { pending = 0 } END { exit pending }' "$ROOT/requirements-voice.lock"; then :; else
  fail "every requirement in requirements-voice.lock needs a hash"
fi
ok "Voice dependencies install by default from a hashed lock"

if grep -Ein 'command -v git|git (clone|fetch|merge|pull)|Require-Command "git"' \
  "$ROOT/install.sh" "$ROOT/update.sh" "$ROOT/uninstall.sh" \
  "$ROOT/install.ps1" "$ROOT/update.ps1" "$ROOT/uninstall.ps1"; then
  fail "Git dependency found in lifecycle scripts"
fi
ok "Lifecycle scripts do not require Git"

grep -Fq 'releases/download/v${release_version}' "$ROOT/install.sh" || fail "installer does not pin a versioned source archive"
grep -Fq 'releases/download/v${RELEASE_VERSION}' "$ROOT/update.sh" || fail "updater does not pin a versioned source archive"
if grep -Fq 'archive/refs/heads/main' "$ROOT/install.sh" "$ROOT/install.ps1"; then
  fail "installer can download an unpinned main archive"
fi
grep -Fq 'SHA-256 verification' "$ROOT/install.sh" || fail "installer source checksum verification is missing"
grep -Fq 'sha256sum' "$ROOT/install.sh" || fail "installer SHA-256 digest calculation is missing"
grep -Fq 'Get-FileHash -Algorithm SHA256' "$ROOT/install.ps1" || fail "PowerShell installer checksum verification is missing"
grep -Fq 'assert_runtime_ready' "$ROOT/install.sh" || fail "installer readiness gate is missing"
grep -Fq 'assert_runtime_ready' "$ROOT/update.sh" || fail "updater readiness gate is missing"
grep -Fq 'Assert-RuntimeReady' "$ROOT/install.ps1" || fail "PowerShell installer readiness gate is missing"
grep -Fq 'Assert-RuntimeReady' "$ROOT/update.ps1" || fail "PowerShell updater readiness gate is missing"
grep -Fq 'Installation prepared; TrinaxAI is not running.' "$ROOT/install.sh" || fail "installer no-start status is misleading"
grep -Fq 'if [ "$START_NOW" = "1" ]; then' "$ROOT/install.sh" || fail "installer live URLs are not conditional on startup"
grep -Fq 'configured_models()' "$ROOT/install.sh" || fail "installer does not read persisted model configuration"
grep -Fq 'for model in "${MODELS[@]}"; do' "$ROOT/install.sh" || fail "installer model checks do not use persisted models"
grep -Fq 'Model downloads deferred; run the installer again when you are ready.' "$ROOT/install.sh" || fail "POSIX no-model mode is not deferred"
grep -Fq 'if [ "$INSTALL_MODELS" = "1" ]; then' "$ROOT/install.sh" || fail "POSIX installer model verification is not conditional"
grep -Fq 'Model downloads skipped; model preparation is deferred.' "$ROOT/install.ps1" || fail "PowerShell no-model mode is not deferred"
grep -Fq 'if (-not $NoModels)' "$ROOT/install.ps1" || fail "PowerShell installer model verification is not conditional"
grep -Fq 'runtime readiness check deferred' "$ROOT/update.sh" || fail "POSIX updater no-restart readiness is not deferred"
grep -Fq 'runtime readiness check deferred' "$ROOT/update.ps1" || fail "PowerShell updater no-restart readiness is not deferred"
grep -Fq -- '--no-recovery' "$ROOT/uninstall.sh" || fail "uninstaller can leave the recovery server running"
posix_autostart_guard_line="$(grep -nF 'if [ "$START_NOW" = "1" ] && [ "$ENABLE_AUTOSTART" = "1" ]; then' "$ROOT/install.sh" | tail -n 1 | cut -d: -f1)"
[ -n "$posix_autostart_guard_line" ] || fail "installer autostart is not gated on startup"
posix_autostart_block="$(sed -n "${posix_autostart_guard_line},$((posix_autostart_guard_line + 3))p" "$ROOT/install.sh")"
grep -Fq 'python service_manager.py enable-autostart' <<< "$posix_autostart_block" || fail "installer autostart command is outside the no-start guard"
posix_autostart_test_block="$TMP_DIR/posix-autostart-block.sh"
sed -n "${posix_autostart_guard_line},$((posix_autostart_guard_line + 8))p" "$ROOT/install.sh" > "$posix_autostart_test_block"
if (
  START_NOW=0 ENABLE_AUTOSTART=1
  python() { touch "$TMP_DIR/posix-autostart-called"; }
  print_info() { :; }
  print_ok() { :; }
  print_warn() { :; }
  SCRIPT_DIR="$TMP_DIR"
  source "$posix_autostart_test_block"
  [ ! -e "$TMP_DIR/posix-autostart-called" ]
); then
  ok "POSIX --no-start skips autostart execution"
else
  fail "POSIX --no-start invoked autostart"
fi
configured_models_test="$TMP_DIR/configured-models.sh"
awk '/^env_file_value\(\) \{/{capture=1} /^ollama_model_installed\(\) \{/{exit} capture' "$ROOT/install.sh" > "$configured_models_test"
printf '%s\n' \
  'TRINAXAI_MODEL_CODE=custom-code' \
  'TRINAXAI_MODEL_DEEP=custom-deep' \
  'TRINAXAI_MODEL_GENERAL=custom-general' \
  'TRINAXAI_MODEL_FAST=custom-fast' \
  'TRINAXAI_EMBED=custom-embed' > "$TMP_DIR/.env"
configured_models_output="$(cd "$ROOT" && SCRIPT_DIR="$TMP_DIR" PYTHON_BIN="$(command -v python3)" \
  bash -c 'source "$1"; configured_models; printf "%s\\n" "${MODELS[@]}"' _ "$configured_models_test")"
expected_models=$'custom-general\ncustom-code\ncustom-fast\ncustom-embed\ncustom-deep'
[ "$configured_models_output" = "$expected_models" ] || fail "POSIX installer ignored persisted model configuration"
ok "POSIX installer reads persisted model configuration"
grep -Fq 'Installation prepared; TrinaxAI is not running.' "$ROOT/install.ps1" || fail "PowerShell installer no-start status is misleading"
grep -Fq 'function Get-ConfiguredModels' "$ROOT/install.ps1" || fail "PowerShell installer does not read persisted model configuration"
grep -Fq '$Models = @(Get-ConfiguredModels)' "$ROOT/install.ps1" || fail "PowerShell installer model checks do not use persisted models"
ps_autostart_guard_line="$(grep -nF 'if (-not $NoStart -and -not $NoAutostart) {' "$ROOT/install.ps1" | tail -n 1 | cut -d: -f1)"
[ -n "$ps_autostart_guard_line" ] || fail "PowerShell installer autostart is not gated on startup"
ps_autostart_block="$(sed -n "${ps_autostart_guard_line},$((ps_autostart_guard_line + 3))p" "$ROOT/install.ps1")"
grep -Fq '"enable-autostart"' <<< "$ps_autostart_block" || fail "PowerShell installer autostart command is outside the no-start guard"
grep -Fq 'smoke_inference' "$ROOT/install.sh" || fail "installer smoke inference is missing"
grep -Fq 'smoke' "$ROOT/update.sh" || fail "updater smoke inference is missing"
grep -Fq 'detect_hardware' "$ROOT/install.sh" || fail "installer hardware detection is not canonical"
grep -Fq 'model_recommendations' "$ROOT/install.sh" || fail "installer model recommendations are not canonical"
grep -Fq 'select_profile' "$ROOT/install.sh" || fail "installer profile selection is not canonical"
grep -Fq 'detect_hardware' "$ROOT/install.ps1" || fail "PowerShell installer hardware detection is not canonical"
grep -Fq 'model_recommendations' "$ROOT/install.ps1" || fail "PowerShell installer model recommendations are not canonical"
grep -Fq 'select_profile' "$ROOT/install.ps1" || fail "PowerShell installer profile selection is not canonical"
grep -Fq 'INTERACTIVE="${TRINAXAI_INTERACTIVE:-1}"' "$ROOT/update.sh" || fail "shell updater is not guided by default"
grep -Fq '$Interactive = $true' "$ROOT/update.ps1" || fail "PowerShell updater is not guided by default"
grep -Fq 'qwen3-embedding:4b' "$ROOT/uninstall.sh" || fail "shell purge misses the current large embedding model"
grep -Fq 'qwen3-embedding:4b' "$ROOT/uninstall.ps1" || fail "PowerShell purge misses the current large embedding model"
ok "Release pinning, checksums, canonical profiles, readiness gates, and embedding purge checks found"

# A lifecycle script must never kill by a word on the command line: `pkill -f ollama`
# also ends the script that was started with --remove-ollama and every program that
# merely mentions the word.
for script in uninstall.sh update.sh; do
  if grep -En 'pkill[^|;&]*[[:space:]]-[A-Za-z]*f' "$ROOT/$script" >/dev/null; then
    fail "$script kills processes by command-line text (pkill -f)"
  fi
  grep -Fq 'pkill -TERM -x ollama' "$ROOT/$script" || fail "$script does not stop Ollama by exact process name"
done
ok "Lifecycle scripts stop Ollama by exact process name, never by command-line text"

grep -Fq 'python3 -m pip --version' "$ROOT/install.sh" || fail "installer does not check pip availability"
grep -Fq 'python3 -m venv --help' "$ROOT/install.sh" || fail "installer does not check venv availability"
grep -Fq 'process.versions.node.split(".")[0]) >= 22' "$ROOT/install.sh" || fail "installer does not refresh an old Node.js runtime"
grep -Fq 'https://nodejs.org/dist/index.json' "$ROOT/install.sh" || fail "installer has no verified Node.js fallback"
grep -Fq 'SHASUMS256.txt' "$ROOT/install.sh" || fail "installer does not verify the Node.js archive manifest"
if (cd "$ROOT" && TRINAXAI_HOME=relative bash install.sh --dry-run >"$TMP_DIR/relative-install.out" 2>&1); then
  fail "installer accepted a relative installation directory"
fi
grep -Fq 'absolute path' "$TMP_DIR/relative-install.out" || fail "relative installation path error is unclear"
ok "Linux dependency and installation-path guards found"

if (cd "$ROOT" && TRINAXAI_UPDATE_SOURCE_URL='https://github.com/TrinaxCode/TrinaxAI/archive/refs/heads/main.tar.gz' bash update.sh --dry-run >/dev/null 2>&1); then
  fail "updater accepted an unchecksummed main archive"
fi
ok "Unchecksummed main archive is rejected before update"

for script in install.sh update.sh uninstall.sh; do
  output="$TMP_DIR/${script}.out"
  if ! (cd "$ROOT" && bash -u "$script" --dry-run >"$output" 2>&1); then
    cat "$output" >&2
    fail "dry-run failed: $script"
  fi
  grep -Fq 'Open TrinaxAI at' "$output" || fail "missing Open TrinaxAI at: $script"
  if grep -Eiq 'unbound variable|unbound variable' "$output"; then
    fail "unbound variable reported: $script"
  fi
ok "dry-run passed: $script"
done

# Client-first guided flow: language, up-front questions, plan, and Spanish answers.
for script in install.sh update.sh uninstall.sh; do
  grep -Fq 'language_prev' "$ROOT/$script" || fail "--language VALUE is not recognised before the language question: $script"
  grep -Fq '" [S/n]"' "$ROOT/$script" || fail "Spanish yes/no prompt suffix is missing: $script"
done
for script in install.ps1 update.ps1 uninstall.ps1; do
  grep -Fq '"[S/n]"' "$ROOT/$script" || fail "Spanish yes/no prompt suffix is missing: $script"
done
grep -Fq 'Select language / Selecciona idioma' "$ROOT/install.ps1" || fail "PowerShell installer does not ask for a language"
grep -Fq 'PreferencesCollected' "$ROOT/install.ps1" || fail "PowerShell installer asks its questions twice"
grep -Fq 'collect_preferences' "$ROOT/install.sh" || fail "POSIX installer does not ask its questions up front"
grep -Fq 'preflight_checks' "$ROOT/install.sh" || fail "POSIX installer has no preflight checks"
for script in install.sh update.sh uninstall.sh; do
  yes_no_test="$TMP_DIR/yes-no-$script"
  awk '/^ask_yes_no\(\) \{/{capture=1} capture{print} capture && /^\}/{exit}' "$ROOT/$script" > "$yes_no_test"
  [ -s "$yes_no_test" ] || fail "ask_yes_no not found: $script"
  answer() { # language, default, reply
    (
      LANGUAGE="$1" INTERACTIVE=1
      ask() { printf '%s' "$REPLY_TEXT"; }
      source "$yes_no_test"
      REPLY_TEXT="$3"
      ask_yes_no "question" "$2"
    )
  }
  answer es n "sí" || fail "Spanish 'sí' was read as no: $script"
  answer es n "S" || fail "Spanish 'S' was read as no: $script"
  answer es n "n" && fail "Spanish 'n' was read as yes: $script"
  answer es n "" && fail "Spanish default-no changed: $script"
  answer es y "n" && fail "Spanish 'n' was read as yes on default-yes: $script"
  answer es y "" || fail "Spanish default-yes changed: $script"
  answer en n "y" || fail "English 'y' was read as no: $script"
  answer en n "s" && fail "English 's' was read as yes: $script"
done
ok "Yes/no answers work in English and Spanish"

plan_output="$TMP_DIR/install-plan.out"
(cd "$ROOT" && bash install.sh --dry-run --language es --no-models --no-autostart >"$plan_output" 2>&1) || fail "install dry-run with a language failed"
grep -Fq 'Plan de instalación' "$plan_output" || fail "installer plan is not localized"
grep -Fq 'Descargar modelos ahora: No' "$plan_output" || fail "installer plan ignores --no-models"
grep -Fq 'Iniciar con tu equipo: No' "$plan_output" || fail "installer plan ignores --no-autostart"
grep -Fq 'Acceso desde otros dispositivos: No' "$plan_output" || fail "installer plan does not default to this computer only"
grep -Fq 'Instalar voz (dictado y modo llamada): Sí' "$plan_output" || fail "installer plan does not install voice by default"
if grep -q "$(printf '\033')" "$plan_output"; then fail "installer output captured to a file contains color escape codes"; fi
# No-color mode must leave every color variable empty (a typo once left a literal "=" in NC/BOLD).
for script in install.sh update.sh uninstall.sh setup_trinaxai.sh; do
  if grep -Eq "(NC|BOLD|RED|GREEN|BLUE|YELLOW|CYAN)=''=" "$ROOT/$script"; then fail "$script assigns a stray '=' in its no-color block"; fi
done
(cd "$ROOT" && bash install.sh --dry-run --language es --no-models --lan-access >"$plan_output" 2>&1) || fail "install dry-run with --lan-access failed"
grep -Fq 'Acceso desde otros dispositivos: Sí' "$plan_output" || fail "installer plan ignores --lan-access"
grep -Fq 'TU-IP-LAN' "$plan_output" || fail "dry-run with --lan-access does not announce the LAN link"
(cd "$ROOT" && TRINAXAI_LAN_ACCESS=1 bash install.sh --dry-run --language en --no-models --no-lan-access >"$plan_output" 2>&1) || fail "install dry-run with --no-lan-access failed"
grep -Fq 'Access from other devices: No' "$plan_output" || fail "--no-lan-access does not override TRINAXAI_LAN_ACCESS"
(cd "$ROOT" && bash install.sh --dry-run --language en --no-models --no-voice >"$plan_output" 2>&1) || fail "install dry-run with --no-voice failed"
grep -Fq 'Install voice (speech-to-text, call mode): No' "$plan_output" || fail "installer plan ignores --no-voice"
if grep -Fq 'YOUR-LAN-IP' "$plan_output"; then fail "dry-run announces a LAN link although LAN access is off"; fi
grep -Fq 'This computer only' "$plan_output" || fail "dry-run does not say TrinaxAI stays on this computer"
# The updater keeps the .env, so its dry-run tells the truth about LAN access too.
update_root="$TMP_DIR/update-root"
mkdir -p "$update_root"
printf 'TRINAXAI_PWA_HOST=127.0.0.1\n' >"$update_root/.env"
(cd "$ROOT" && TRINAXAI_UPDATE_ROOT="$update_root" bash update.sh --dry-run --language en >"$plan_output" 2>&1) || fail "update dry-run (LAN off) failed"
if grep -Fq 'YOUR-LAN-IP' "$plan_output"; then fail "update dry-run announces a LAN link although LAN access is off"; fi
grep -Fq 'This computer only' "$plan_output" || fail "update dry-run does not say TrinaxAI stays on this computer"
printf 'TRINAXAI_PWA_HOST=0.0.0.0\n' >"$update_root/.env"
(cd "$ROOT" && TRINAXAI_UPDATE_ROOT="$update_root" bash update.sh --dry-run --language en >"$plan_output" 2>&1) || fail "update dry-run (LAN on) failed"
grep -Fq 'YOUR-LAN-IP' "$plan_output" || fail "update dry-run hides the LAN link although LAN access is on"
(cd "$ROOT" && bash install.sh --dry-run --language en >"$plan_output" 2>&1) || fail "english install dry-run failed"
grep -Fq 'Installation plan' "$plan_output" || fail "installer plan is missing in English"
ok "Installer shows a localized plan before it changes anything"

if command -v node >/dev/null 2>&1 && [ -f "$ROOT/npm-package/test/cli.test.js" ]; then
  (cd "$ROOT/npm-package" && node test/cli.test.js >/dev/null) || fail "npm launcher checks failed"
  ok "npm launcher checks passed"
fi

if command -v python3 >/dev/null 2>&1; then
  generated="$TMP_DIR/continue-config.yaml"
  python3 "$ROOT/scripts/generate_continue_config.py" --root "$ROOT" --output "$generated" --profile 8gb >/dev/null
  grep -Fq '# Generated automatically for TrinaxAI profile 8gb.' "$generated" || fail "Continue profile marker missing"
  grep -Fq 'model: qwen3-embedding:0.6b' "$generated" || fail "Continue embedding profile missing"
  ok "Continue config generation passed"
fi

install_ps1="$ROOT/install.ps1"

if command -v pwsh >/dev/null 2>&1; then
  for script in install.ps1 update.ps1 uninstall.ps1; do
    output="$TMP_DIR/${script}.out"
    pwsh -NoProfile -ExecutionPolicy Bypass -File "$ROOT/$script" -DryRun >"$output" 2>&1 || {
      cat "$output" >&2
      fail "PowerShell dry-run failed: $script"
    }
    grep -Fq 'Open TrinaxAI at' "$output" || fail "missing PowerShell links: $script"
    ok "PowerShell dry-run passed: $script"
  done
else
  printf '[INFO] pwsh not installed; PowerShell execution checks skipped\n'
fi

printf 'Installer dry-run checks passed.\n'
