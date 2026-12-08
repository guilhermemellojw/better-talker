# Instrumentação sobre o APK release (BETA-TESTABILITY/P10.1)

## Opt-in
Propriedade Gradle `releaseInstrumentation` (padrão ausente/false):
```bash
cd android
./gradlew :app:assemblePublicAppReleaseAndroidTest \
  -PreleaseInstrumentation=true --offline --no-daemon
```
Sem a propriedade, `testBuildType` permanece `debug` e o único task disponível é `assemblePublicAppDebugAndroidTest`.

## Assinatura
Quando `BT_KEYSTORE_*`/`keystore.properties` estão disponíveis **e** o opt-in está ativo, o `<flavor>ReleaseAndroidTest` recebe o mesmo `signingConfigs.release` do APK de homologação — necessário para instalar o test APK sobre o app release. Sem segredo, nada é alterado: o build compila com a assinatura padrão de teste e **não** representa homologação.

`debuggable` do release continua `false`; nenhuma atividade exportada, flag de runtime ou BuildConfig é adicionada. `ProviderSource` mantém o default produtivo e o fake existe somente em source sets de teste.

## Compilação sem segredo (realizado)
```bash
./gradlew :app:assemblePublicAppReleaseAndroidTest -PreleaseInstrumentation=true ...
./gradlew :app:assemblePublicAppDebugAndroidTest :app:testPublicAppDebugUnitTest ...
./gradlew :app:assemblePublicAppRelease -PreleaseInstrumentation=true ...
```
A compilação prova apenas que os tasks existem e o código compila. **Não** prova assinatura com a chave privada nem instrumentação executada (sem ADB/dispositivo).

## Inspeção local
```bash
chmod +x android/inspect-instrumentation-apks.sh
android/inspect-instrumentation-apks.sh \
  android/app/build/outputs/apk/publicApp/release/app-release.apk \
  android/app/build/outputs/apk/androidTest/publicApp/release/app-publicApp-release-androidTest.apk
```
O script imprime SHA-256, applicationId, flag `debuggable`, certificados quando `apksigner` está disponível e procura marcadores do fake no DEX do test APK.

## Handoff
- **C**: pipeline de assinatura/artefatos e verificação do par app/test com o mesmo certificado; nenhum workflow foi alterado por A.
- **D**: testes `androidTest`, incluindo AI-09 end-to-end com `ProviderSource` fake; arquivos de D não foram tocados.
