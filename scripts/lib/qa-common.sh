#!/usr/bin/env bash
# Helpers compartilhados de QA entre `preflight-install.sh` e `safe-instrument.sh`.
#
# Regras:
# - funções puras: só leem/informam; quem aborta é o script chamador;
# - nada aqui instala, desinstala, limpa ou escreve no aparelho;
# - caminhos de ferramentas vêm de ANDROID_HOME (default ~/Android/Sdk).
set -uo pipefail

QA_PKG_RELEASE="com.bettertalker.app"
QA_PKG_DEBUG="com.bettertalker.app.debug"
QA_PKG_TEST="com.bettertalker.app.debug.test"
QA_CERT_RELEASE="ad1b0a302256a66aa083d76b767291eb2e3c8c4b07f07ae741dd99716233bba4"
QA_CERT_DEBUG="1389b756e137d59de009375ba366e0bc41318fbca5cf1d427adc39246dfd62a8"
QA_A34_MODEL="SM-A346M"

qa_sdk_dir() { echo "${ANDROID_HOME:-$HOME/Android/Sdk}"; }

qa_find_tool() { # <aapt2|apksigner>
  local name="$1"
  ls -1 "$(qa_sdk_dir)"/build-tools/*/"$name" 2>/dev/null | tail -1
}

qa_apk_package() { # <apk>
  local aapt2="${AAPT2:-$(qa_find_tool aapt2)}"
  [ -n "$aapt2" ] || return 1
  # sem `exit` no awk: aapt2 pode receber SIGPIPE com pipefail
  "$aapt2" dump badging "$1" 2>/dev/null \
    | awk -F"'" '/^package:/ && !found {print $2; found=1}'
}

qa_apk_version_code() { # <apk>
  local aapt2="${AAPT2:-$(qa_find_tool aapt2)}"
  [ -n "$aapt2" ] || return 1
  "$aapt2" dump badging "$1" 2>/dev/null \
    | awk -F"'" '/^package:/ && !found {print $4; found=1}'
}

qa_apk_cert() { # <apk>
  local signer="${APKSIGNER:-$(qa_find_tool apksigner)}"
  [ -n "$signer" ] || return 1
  # apksigner 36: "Signer #1 certificate SHA-256 digest: ...";
  # apksigner 37+: "V2 Signer: certificate SHA-256 digest: ...".
  # awk lê toda a entrada (sem SIGPIPE com pipefail) e imprime só o primeiro.
  "$signer" verify --print-certs "$1" 2>/dev/null \
    | awk 'match($0, /^(Signer #1 certificate|V[0-9]+ Signer: certificate) SHA-256 digest: /) && !found {sub(/^.*SHA-256 digest: /, ""); print; found=1}'
}

qa_apk_target_package() { # <test-apk>
  local aapt2="${AAPT2:-$(qa_find_tool aapt2)}"
  [ -n "$aapt2" ] || return 1
  "$aapt2" dump xmltree "$1" --file AndroidManifest.xml 2>/dev/null \
    | awk 'match($0, /targetPackage[^=]*="([^"]*)"/) && !found {s=substr($0, RSTART, RLENGTH); sub(/^targetPackage[^=]*="/, "", s); sub(/"$/, "", s); print s; found=1}'
}

qa_apk_instrumentation_runner() { # <test-apk>
  local aapt2="${AAPT2:-$(qa_find_tool aapt2)}"
  [ -n "$aapt2" ] || return 1
  "$aapt2" dump xmltree "$1" --file AndroidManifest.xml 2>/dev/null \
    | awk 'match($0, /androidx\.test\.runner\.[A-Za-z0-9_.$]*/) && !found {print substr($0, RSTART, RLENGTH); found=1}'
}

qa_devices_all() { # linhas "serial<TAB>state"
  adb devices 2>/dev/null | awk 'NR>1 && NF>=2 {print $1"\t"$2}'
}

qa_adb_state() { # <serial>
  adb devices 2>/dev/null \
    | awk -v s="$1" '$1==s && !found {print $2; found=1}'
}

qa_readprop() { # <serial> <prop>
  adb -s "$1" shell getprop "$2" 2>/dev/null | tr -d '\r'
}

qa_installed_path() { # <serial> <pkg>
  adb -s "$1" shell pm path "$2" 2>/dev/null \
    | tr -d '\r' \
    | awk '/^package:/ && !found {sub(/^package:/, ""); print; found=1}'
}

qa_installed_version_code() { # <serial> <pkg>
  adb -s "$1" shell dumpsys package "$2" 2>/dev/null \
    | awk 'match($0, /versionCode=[0-9][0-9]*/) && !found {s=substr($0, RSTART, RLENGTH); sub(/^versionCode=/, "", s); print s; found=1}'
}

qa_pull_installed_apk() { # <serial> <pkg> <dest>
  local path
  path="$(qa_installed_path "$1" "$2")"
  [ -n "$path" ] || return 1
  adb -s "$1" pull "$path" "$3" >/dev/null 2>&1 || return 1
  [ -s "$3" ]
}

qa_cert_matches() { # <apk> <expected-cert>
  local got
  got="$(qa_apk_cert "$1")"
  [ -n "$got" ] && [ "$got" = "$2" ]
}
