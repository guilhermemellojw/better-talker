# P101 — update integrity (beta.1 → beta.2)

**Owner:** C (implementação P8-7). **D:** revisor independente.  
**Escopo:** somente `androidTest`/utilitários de teste. Não altera P9 físico, produção, Gradle, versão ou artifacts.

## O que faz

- inventário sanitizado das 17 tabelas + schema/`room_master_table`;
- hashes canônicos por linha/tabela, IDs HMAC e arquivos com SHA-256;
- proveniência do chat (válida/inválida/rejeitada) sem exportar payload;
- snapshot `VACUUM INTO` + validação `integrity_check`/`foreign_key_check`/`user_version`;
- comparação before × after × restore; diferenças só por hash;
- fixture sintética em DB real do app (`P101-SYNTH-*`), com guarda contra dados não sintéticos;
- restauração destrutiva guardada por SHA-256 e argumento explícito.

## Pré-condições

- APK release `com.bettertalker.app` instalado (não `.debug`).
- test APK release assinado com o mesmo certificado; `targetPackage=com.bettertalker.app`.
- dispositivo dedicado, sem dados pessoais; rede/LLM desligados.
- `-PreleaseInstrumentation=true` para compilar o test APK release (Gradle de A).
- Nenhum `connectedAndroidTest` sem autorização G3.

## Comandos (laboratório; não execute sem G3)

```bash
# compilar (host)
./gradlew :app:assemblePublicAppReleaseAndroidTest -PreleaseInstrumentation=true

# instalar APK beta.1 + test APK (G3)
adb install -r app-release.apk
adb install -r app-publicApp-release-androidTest.apk

# capturar baseline sintética (beta.1)
adb shell am instrument -w \
  -e class com.bettertalker.app.beta.update.P101SnapshotTest#captureBefore \
  -e p101RunId beta1-to-beta2-001 -e p101Seed true \
  com.bettertalker.app.test/androidx.test.runner.AndroidJUnitRunner

# atualizar para beta.2 (G3), abrir uma vez, force-stop

# capturar depois
adb shell am instrument -w \
  -e class com.bettertalker.app.beta.update.P101SnapshotTest#captureAfter \
  -e p101RunId beta1-to-beta2-001 \
  com.bettertalker.app.test/androidx.test.runner.AndroidJUnitRunner

# comparar
adb shell am instrument -w \
  -e class com.bettertalker.app.beta.update.P101CompareTest#compareBeforeAfter \
  -e p101RunId beta1-to-beta2-001 \
  com.bettertalker.app.test/androidx.test.runner.AndroidJUnitRunner

# recuperação sintética (destrutiva; hash do before.db)
adb shell am instrument -w \
  -e class com.bettertalker.app.beta.update.P101RestoreTest#restoreBefore \
  -e p101RunId beta1-to-beta2-001 -e p101Restore true \
  -e p101ConfirmSha256 <sha256-do-before.db> \
  com.bettertalker.app.test/androidx.test.runner.AndroidJUnitRunner
```

## Arquivos gerados (sandbox do app)

```
files/p101/<runId>/
  salt.hex
  before.db / after.db
  before-inventory.json / after-inventory.json
  before-manifest.json / after-manifest.json
  compare.json
  restore-inventory.json / restore-compare.json
```

O snapshot e o salt são **locais**. Para o host, copie com autorização e mantenha o snapshot fora do sandbox antes do update. GitHub recebe apenas contagens/hashes/veredito.

## Segurança

- `captureBefore` exige `p101Seed=true`; `captureAfter` exige baseline P101; `restoreBefore` exige `p101Restore=true` + SHA.
- `P101UpdateFixture` aborta se houver nota/pasta/dados fora de `P101-SYNTH`/demo conhecido.
- Nunca chame `clearAllTables`, `pm clear` ou uninstall como parte do teste.
- O `P101Inventory` não grava título, texto, payload, caminho, credencial ou UID Firebase.
- `p101Cleanup=true` remove apenas IDs/arquivos `p101-*` (método `cleanupSynthetic`).

## Limites

- Não prova assinatura nem compatibilidade de certificado (C/G2).
- Não executa ADB/instalação/restauração real nesta fase.
- `VACUUM INTO` requer SQLite >= 3.27 (A34/API 34 OK); fallback triplo exige implementação/aprovação separada.
- Se o DB tiver migração beta.2, o comparador de schema v27 falha de propósito; revisar o procedimento.
