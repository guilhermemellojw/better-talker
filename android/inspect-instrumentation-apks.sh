#!/usr/bin/env bash
# BETA-TESTABILITY/P10.1 — inspeção local de APKs (sem ADB, sem segredos).
# Uso: inspect-instrumentation-apks.sh <app.apk> <test.apk>
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "Uso: $0 <app.apk> <test.apk>" >&2
  exit 2
fi

APP_APK=$1
TEST_APK=$2
APKANALYZER=${APKANALYZER:-apkanalyzer}

for apk in "$APP_APK" "$TEST_APK"; do
  if [ ! -f "$apk" ]; then
    echo "APK ausente: $apk" >&2
    exit 2
  fi
  echo "=== $apk"
  sha256sum "$apk"
  echo "entradas: $(unzip -l "$apk" | tail -1 | xargs)"
  if command -v "$APKANALYZER" >/dev/null 2>&1; then
    echo "applicationId: $("$APKANALYZER" manifest application-id "$apk")"
    if "$APKANALYZER" manifest print "$apk" | grep -qi 'android:debuggable="true"'; then
      echo "debuggable: TRUE (inaceitável para release)"
    else
      echo "debuggable: ausente/false"
    fi
  else
    echo "apkanalyzer indisponível (APKANALYZER=$APKANALYZER)"
  fi
  if command -v apksigner >/dev/null 2>&1; then
    apksigner verify --print-certs "$apk" || echo "apksigner: APK não assinado"
  else
    echo "apksigner indisponível — assinatura deve ser conferida por C"
  fi
done

echo "=== isolamento do fake no APK de teste"
for marker in ProviderSourceTest FakeProviderSource releaseInstrumentation; do
  if unzip -p "$TEST_APK" classes.dex | strings | grep -q "$marker"; then
    echo "$marker: PRESENTE (revisar)"
  else
    echo "$marker: AUSENTE"
  fi
done
