# hl/sensory — pure Helios sensory contracts (Wave 5B)

Port of the Synap sensory surfaces (`src/sensory/audio_engine.py`,
`src/sensory/vision_engine.py`, `src/gateway/routes/sensory.py`) to Helios
v4.22.0. The modules are self-contained and only import siblings
(`./audio.hl`, `./vision.hl`) because parent imports are rejected by the
project-root rule.

## Modules

| Module | Contracts | Tests |
|---|---|---|
| `audio.hl` | Language hint normalization (`resolve_transcription_language`: missing/empty/auto/invalid -> `"auto"`, ISO 2–3 letter codes lowercased). Voice resolution (`resolve_voice`), `default_tts_voice` (`SYNAP_TTS_VOICE`, default `em_alex`), `split_speech_chunks` (sentence -> clause -> whitespace, default 220). `normalize_for_speech` (code blocks, backticks, markdown links, bare-URL domain replacements, °C/%, CABA/SMN/prob./mín/máx, bullets, slashes, parentheses, symbols, punctuation). Audio format sniffing (`detect_audio_format`: WAV/WebM/MP3/OGG/FLAC magic bytes, ID3 + MPEG frame sync), extension matching, `validate_audio_upload` (empty -> `empty`, >25 MiB -> `too_large`, canonical WAV >600 s -> `too_long`, unknown/mismatched -> `unsupported_format`/`invalid_magic`/`extension_mismatch`). `stt_backends` + `resolve_stt_backend` for `faster_whisper` (default) and `tinyasr`; `stt_readiness`/`tts_readiness` return honest 200/503 (never fake transcription). | 17 |
| `vision.hl` | Image sniffing (`detect_image_format`: PNG/JPEG/WebP magic bytes), extension matching, `validate_image_upload` (empty, >20 MiB, `<32px`, `>8192px` or >32 MP, format/magic/extension mismatch). Geometry: `orientation_for`, `aspect_ratio` (4-decimal rounded), `aspect_label` (named buckets within 0.02, else reduced `w:h`), `letterbox_plan` (SCRFD 640x640 `min(640/w, 640/h)`, int truncation, top-left pad). Threshold helpers (`DEFAULT_IDENTIFY_THRESHOLD = 0.40`). Safe metadata: `sanitize_filename` (basename only, `[A-Za-z0-9._-]`, ≤128 bytes) and `image_metadata_json` (fixed field set, no EXIF/paths). `vision_readiness`/`vision_readiness_at` return 503 when SCRFD or ArcFace weights are absent; USearch index absence is not a failure. | 13 |
| `registry.hl` | Unified descriptor tables: `sensory_routes` (all 9 routes with methods, operation, capability, request kinds, 200/503 defaults), `sensory_capabilities` (5 capability descriptors with backend, required weights, unavailable hint), `find_route`/`is_sensory_path`/`routes_for_capability`/`capability_descriptor`. Status mapping `status_for_reason` and `error_kind_for_reason`/`status_for_error_kind`: `""` -> 200; `empty`/`missing_field`/`invalid_payload`/`missing_name`/`missing_image`/`resolution_too_small` -> 400; `too_large`/`too_long`/`resolution_too_large` -> 413; `unsupported_format`/`extension_mismatch`/`invalid_magic` -> 415; `backend_unavailable` -> 503; unknown -> 500. `audio_http_outcome` and `vision_http_outcome` turn validations into `HttpOutcome`; `readiness_http_status`/`readiness_outcome` map readiness 200/503. | 10 |

Total: 40 `test_*` functions (17 audio, 13 vision, 10 registry).

## TinyASR vs faster-whisper

| Aspect | `faster_whisper` (current default) | `tinyasr` (candidate) |
|---|---|---|
| Model | Whisper `tiny` via CTranslate2 (`DEFAULT_WHISPER_MODEL = "tiny"`) | `TelegramMessenger/TinyASR`, INT4 Zipformer |
| Runtime / device | `faster-whisper`, CPU pool (`int8`, 4 threads) | `tinyasr`, CPU, off-GPU |
| Footprint | Single multilingual checkpoint (cached by runtime) | ~30–38 MiB per language pack (`min_pack_mib 30.0`, `max_pack_mib 38.0`) |
| Language | Single model; optional language hint | Per-language packs; language hint selects pack |
| Readiness | 503 when dependency/model missing (`audio::stt_readiness`) | 503 when language pack missing; no fake transcript |

Migration notes:

1. Keep `faster_whisper` as the default: `resolve_stt_backend("")`, `"auto"`,
   `"faster-whisper"` and `"whisper"` all resolve to it. `"tinyasr"` /
   `"TINY_ASR"` selects the candidate; anything else is a typed error.
2. Install one INT4 Zipformer language pack (~30–38 MiB) per required
   language under the audio model directory; weights are not shipped in this
   repository and the pure layer never invents output.
3. Gate every request on readiness (`stt_readiness(spec, weights_present)`):
   only `status_code == 200` may transcribe; otherwise surface 503.
   `presence_briefing` / TTS follow the same rule via `tts_readiness`.
4. Language handling stays `resolve_transcription_language`: the request owns
   the hint and missing/empty/`auto` must auto-detect instead of forcing `es`.
5. The spec is declarative (runtime, device, quantization, pack bounds); there
   is no TinyASR ONNX graph or tokenizer bridge in pure Helios yet.

## Helios v4.22.0 findings

- `std::audio` is waveform synthesis and WAV I/O only: `sine_wave`,
  `square_wave`, `sawtooth_wave`, `white_noise`, `adsr_envelope`, `mix`,
  `write_wav`, `read_wav`, `wav_info`, `to_html_player`. It has no STT/TTS, no
  resampling, no codec/container parser (WebM/MP3/OGG/FLAC) and no duration
  probe, so magic-byte sniffing, WAV header duration and upload guards live in
  `audio.hl`. Decoding/transcription remains effectful backend work.
- `std::onnx` exposes graph introspection and execution:
  `read_file`, `from_bytes`, `input_names`, `output_names`, `input_shape`,
  `summary`, `run`, `run_named`, `onnx_load_int8`, `onnx_infer_int8`,
  `onnx_dequantize`, `onnx_metadata`, `onnx_close`, `onnx_check_compat`. There
  is no audio feature extractor (mel/STFT/fbank) or tokenizer for Zipformer or
  Whisper, so `audio.hl` cannot transcribe. `onnx_check_compat` is used as the
  pure readiness probe for SCRFD/ArcFace in `vision_readiness_at` (plus
  `std::filesystem::exists`). `onnx_load_int8` needs model bytes + config JSON
  and is not exercised in pure tests.
- `std::tensor` has tensor arithmetic and activations but no feature
  extraction/tokenizer; usable for future numeric fixtures, not STT today.
- `std::text::length` counts UTF-8 bytes and `std::text::slice` snaps to
  character boundaries. `split_speech_chunks` and `sanitize_filename` therefore
  bound UTF-8 bytes; for Spanish text a chunk can hold fewer characters than
  the Python character-counted limit (still ≤ `max_chars` bytes).
- `std::regex` is Rust-regex style: inline `(?i)`, lazy `[\s\S]*?` and `$1`
  capture replacements work. There is no replacement callback, so bare-URL
  domain rewriting is a deterministic scanner in `replace_bare_urls`.
- Reserved identifiers hit in this wave: `from`, `end`, `role`, `show`.
  Parameter and field names avoid them (`start_offset`, etc.).
- `std::serde::real` plus `std::serde::json_encode` produce valid JSON for the
  safe image metadata payload.

## Gaps and intentional divergences

- Pure contracts only: no audio decoding, STT/TTS inference, ONNX face
  detection, embedding or OCR execution. Effectful probes
  (`tts_readiness_at`, `vision_readiness_at`, `default_vision_readiness`) are
  `with fs` and are not executed by `helios test`.
- `src/gateway/routes/sensory.py` maps vision engine failures to 500 and
  `/api/vision/status` always returns 200 with `*_model_exists` flags. The
  Helios vision readiness probe returns 503 when SCRFD/ArcFace weights are
  missing, matching the audio honest-unavailable contract; the route table
  notes this divergence.
- Upload byte caps (25 MiB audio, 20 MiB image), the 600 s WAV cap and the
  32px/8192px/32 MP resolution limits are Helios additions; the Python engine
  relies on the ASGI body limit and OpenCV/Whisper behavior.
- `resolve_transcription_language` returns `"auto"` as the auto-detect
  sentinel (Python returns `None`).
- `split_speech_chunks` returns an empty list for non-positive `max_chars`
  instead of raising `ValueError`.
- WAV duration parsing understands the canonical 44-byte PCM layout
  (`fmt ` at 12, `data` at 36); chunks with extra headers yield `-1.0`
  (unknown) and are not rejected. Non-WAV durations are not estimated from
  bitrate; only the byte cap applies.
- `default_tts_voice` treats an empty `SYNAP_TTS_VOICE` as unset and falls
  back to `em_alex` (`std::env::get_or` cannot distinguish unset from empty).
- `std::onnx` / `std::audio` gaps leave TinyASR as a spec and validation
  contract only until an effectful runtime supplies weights, a tokenizer and
  feature extraction.

## Verification

```bash
./scripts/check_helios.sh
helios test hl/sensory/audio.hl     # 17 tests
helios test hl/sensory/vision.hl    # 13 tests
helios test hl/sensory/registry.hl  # 10 tests
```
