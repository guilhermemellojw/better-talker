# P121 — backup seguro da beta.1 (auxiliar)

**Owner:** C. **Revisão:** D. **Escopo:** APK auxiliar de instrumentação; não altera o APK P11 (`a14118d5…`) nem o app de distribuição.

## Por que existe

O test APK do P11 contém a fixture P101 que **semeia** dados sintéticos e exige DB sintético. Para salvar a beta.1 instalada, este APK é construído a partir do commit da beta.1 (`05176ada`, 82 / 6.1.1-beta.1), com `testBuildType 'release'`, e só copia dados; não abre o DB do app nem executa seed.

## Pré-condições (D/G3)

- A34 dedicado, beta.1 `82` instalada, sem dados pessoais; autorização explícita para backup.
- Test APK assinado com o **mesmo certificado release** `ad1b0a30…`; `targetPackage=com.bettertalker.app`.
- App **force-stopped** imediatamente antes da captura; rede/LLM desligados.
- Exportar para local autorizado; nunca enviar conteúdo ao GitHub.

## Comandos (não executados por C)

```bash
# instalar somente o APK auxiliar (mesmo cert; não instala beta.2)
adb install -r app-publicApp-release-androidTest.apk

# 1) snapshot da beta.1 instalada, sem seed
adb shell am force-stop com.bettertalker.app
adb shell am instrument -w \
  -e class com.bettertalker.app.beta.backup.P121BackupTest#captureInstalledBeta1 \
  -e p121Backup true -e p121Authorized true \
  -e p121RunId beta1-before-beta2-001 \
  com.bettertalker.app.test/androidx.test.runner.AndroidJUnitRunner

# 2) exportar do sandbox do test APK (path externo do pacote .test)
adb pull /sdcard/Android/data/com.bettertalker.app.test/files/p121/beta1-before-beta2-001 \
  /caminho/seguro/beta1-before-beta2-001
sha256sum -c SHA256SUMS
```

O manifesto inclui DB+WAL+SHM, `publicacoes/`, `images/`, `backups/`, contagens, `integrity_check`, `foreign_key_check`, `user_version` e hashes. `quiescence.sourceFingerprintStable=true` exige que nada tenha mudado durante a cópia; se falso/falhar, **repita** com o app parado.

## Ensaio sintético (seguro; não toca no app instalado)

```bash
adb shell am instrument -w \
  -e class com.bettertalker.app.beta.backup.P121SyntheticRecoveryTest#rehearsesBackupAndRestoreWithSyntheticData \
  com.bettertalker.app.test/androidx.test.runner.AndroidJUnitRunner
```

Cria DB/arquivos sintéticos no contexto do test APK, faz backup, restaura em outro diretório temporário e verifica hashes/contagens/integrity. Não lê o DB real.

## Restore real (somente autorização específica)

`P121BackupTest#restoreInstalledFromSnapshot` existe como procedimento, mas é **destrutivo** e exige `-e p121Restore true -e p121Authorized true -e p121ConfirmSha256 <sha-do-manifest>`. Só executar após autorização explícita de D, com a beta.1 reinstalada/parada e o snapshot verificado. O restore remove `-wal`/`-shm`/`-journal` antigos e copia DB+arquivos; nunca use `pm clear` como atalho.

## Build/sign

Construído a partir de `05176ada` (beta.1) + este diretório de testes com `-Pp121ReleaseInstrumentation=true`; o APK principal P11 não é reconstruído. O test APK é assinado localmente com o cert release autorizado; `apksigner` e SHA-256 registrados no manifesto de entrega.

## Limitações

- Sem execução neste host; sem ADB/instalação/restauração real.
- `adb pull` de `Android/data` pode variar por dispositivo/versão; validar no A34. Fallback: exportar via `MediaStore`/SAF com autorização, mantendo o snapshot em mídia segura.
- Não cobre preferências/chaves (deliberadamente); cobre DB, anexos, imagens e backups locais.
