# P38-B — Instruções de reprodução

## Pré-requisitos

- Linux host com Java 17, Android SDK/Build-Tools configurados, e rede para dependências já em cache (ou cache Gradle local).
- Acesso ao repo `guilhermemellojw/better-talker`.

## Reproduzir o candidato

```bash
git fetch origin --prune
git worktree add /tmp/p38-b-repro -b repro/p38-b 122bd8924af34b4bf3c757b37590137ffe3655c9
cd /tmp/p38-b-repro/android
```

## Validar

```bash
# Suíte JVM completa
./gradlew :app:testPublicAppDebugUnitTest --no-daemon --max-workers=1 \
  -Dorg.gradle.jvmargs='-Xmx4096m -XX:MaxMetaspaceSize=1024m -XX:+UseSerialGC' \
  -Dkotlin.daemon.jvmargs='-Xmx2048m -XX:MaxMetaspaceSize=512m' \
  -Pkotlin.compiler.execution.strategy=in-process

# Lint
./gradlew :app:lintPublicAppDebug --no-daemon --max-workers=1 \
  -Dorg.gradle.jvmargs='-Xmx4096m -XX:MaxMetaspaceSize=1024m -XX:+UseSerialGC' \
  -Dkotlin.daemon.jvmargs='-Xmx2048m -XX:MaxMetaspaceSize=512m' \
  -Pkotlin.compiler.execution.strategy=in-process

# APKs debug + instrumentação
./gradlew :app:assemblePublicAppDebug :app:assemblePublicAppDebugAndroidTest --no-daemon --max-workers=1 \
  -Dorg.gradle.jvmargs='-Xmx4096m -XX:MaxMetaspaceSize=1024m -XX:+UseSerialGC' \
  -Dkotlin.daemon.jvmargs='-Xmx2048m -XX:MaxMetaspaceSize=512m' \
  -Pkotlin.compiler.execution.strategy=in-process

# syncBeta (aplicável)
./gradlew :app:assembleSyncBetaDebug --no-daemon --max-workers=1 \
  -Dorg.gradle.jvmargs='-Xmx4096m -XX:MaxMetaspaceSize=1024m -XX:+UseSerialGC' \
  -Dkotlin.daemon.jvmargs='-Xmx2048m -XX:MaxMetaspaceSize=512m' \
  -Pkotlin.compiler.execution.strategy=in-process
```

## Artefatos esperados

- `app/build/outputs/apk/publicApp/debug/app-publicApp-debug.apk`
- `app/build/outputs/apk/androidTest/publicApp/debug/app-publicApp-debug-androidTest.apk`
- `app/build/outputs/apk/syncBeta/debug/app-syncBeta-debug.apk`

## Verificação de hashes

```bash
cd /tmp/p38-b-repro/artifacts-p38-b
sha256sum -c SHA256SUMS
```

## Contagens observadas nesta execução

- JVM completa: **4752 tests, 0 failures, 0 errors, 3 skipped**.
- Lint publicAppDebug: **BUILD SUCCESSFUL**.
- assemblePublicAppDebug + assemblePublicAppDebugAndroidTest: **BUILD SUCCESSFUL**.
- assembleSyncBetaDebug: **BUILD SUCCESSFUL**.

## Observações

- Não executar merge na main.
- Não promover P36-A/PR107 como homologado antes do parecer D.
- Não promover PR102/P21.1 como aprovado sem validação formal.
