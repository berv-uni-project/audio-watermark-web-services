# Audio Watermark mobile app

Flutter client for Android and iOS. Requirements 11.1 and 11.11.

## Flavours

| Flavour | Android application id | iOS bundle id | OAuth redirect scheme |
| --- | --- | --- | --- |
| `dev` | `com.audiowatermark.audio_watermark.dev` | `com.audiowatermark.audioWatermark.dev` | `com.audiowatermark.audiowatermark.dev` |
| `staging` | `com.audiowatermark.audio_watermark.staging` | `com.audiowatermark.audioWatermark.staging` | `com.audiowatermark.audiowatermark.staging` |
| `prod` | `com.audiowatermark.audio_watermark` | `com.audiowatermark.audioWatermark` | `com.audiowatermark.audiowatermark` |

The API base URL and Auth0 settings are not in source code. They are compiled in with
`--dart-define-from-file`, one JSON file per flavour in `config/`:

```bash
flutter run   --flavor dev --dart-define-from-file=config/dev.json
flutter build apk --flavor staging --dart-define-from-file=config/staging.json
flutter build ipa --flavor prod    --dart-define-from-file=config/prod.json
```

Keys: `API_BASE_URL`, `AUTH0_DOMAIN`, `AUTH0_CLIENT_ID`, `AUTH0_AUDIENCE`, `AUTH0_REDIRECT_URI`.
The committed files hold placeholders. Copy one to `config/<flavor>.local.json` (git-ignored),
fill in your tenant values, and pass that file instead. In dev on the Android emulator,
`10.0.2.2` is the host machine.

## No secrets in the bundle

Everything in `config/` ends up readable in the app. The Auth0 application is a public client
using Authorization Code with PKCE, so there is no client secret. Do not add one. Tokens go to
platform secure storage (a later task).

If a value is missing, the app starts and shows which keys are missing. `flutter build ... --flavor dev`
without defines still succeeds, which keeps the CI debug build working.

## Redirect scheme

The Auth0 callback is `<scheme>://callback`. The scheme is set in two places that must agree
with `AUTH0_REDIRECT_URI`: `manifestPlaceholders` in `android/app/build.gradle.kts` and the
`AUTH_REDIRECT_SCHEME` build setting of each iOS flavour configuration. Register
`<scheme>://callback` as an allowed callback and logout URL in the Auth0 application.

## iOS flavours

`ios/Runner.xcodeproj` has `Debug-<flavour>`, `Release-<flavour>` and `Profile-<flavour>`
configurations and shared schemes `dev`, `staging`, `prod`. The original `Debug`, `Release` and
`Profile` configurations remain for unflavoured builds. These project edits were made without
Xcode. Open the project once on macOS and run `flutter build ios --flavor dev --no-codesign`
to confirm.

## API client

`lib/api/generated/` is generated from `docs/openapi.yaml` by `tool/generate_client.sh`
(swagger_parser with `package:http`, plain JSON codecs, one typed result per declared status;
settings in `swagger_parser.yaml`). Do not edit it. After an API change, run `make schema` from
the repository root, or `flutter pub get && bash tool/generate_client.sh` here, and commit the
result. CI regenerates the client and fails if it differs from the committed files. On Windows,
run the script from Git Bash or WSL.

```dart
final api = AudioWatermarkApi(http.Client(), baseUrl: Uri.parse(config.apiBaseUrl),
    prepareRequest: (request, _) => request.headers['Authorization'] = 'Bearer $token');
```

## State management and data layer

State management is **Riverpod** (`flutter_riverpod` 3.5.0, pinned). It needs no code generation,
and providers can be overridden with fakes in tests. `connectivity_plus` 7.3.2 reports the network state.

- `lib/data/watermark_repository.dart`: `WatermarkRepository` over the generated client. It
  gets a token from the `AuthService` interface before every call, uploads to pre-signed URLs
  (the PUT never carries the bearer token), and throws only `AppFailure`.
- `lib/data/app_failure.dart`: maps API error bodies and transport or auth exceptions to
  `AppFailure`. The message is the API's own text when it sent one. `isRetryable` says whether
  to offer a retry.
- `lib/state/embed_flow.dart`: inputs, capacity estimate, uploads, Job creation and polling.
  A failure never clears the inputs, and `retry()` skips uploads that succeeded and reuses the
  Job and its `Idempotency-Key`. While the device is offline the notice is shown and requests
  are not sent.
- `lib/state/job_history.dart`, `lib/state/job_poller.dart`: Job list and polling.

The app must override `authServiceProvider` and `repositoryProvider` at start-up.

## Checks

```bash
dart format --output=none --set-exit-if-changed .
flutter analyze --fatal-infos --fatal-warnings
flutter test
flutter build apk --debug --flavor dev
```
