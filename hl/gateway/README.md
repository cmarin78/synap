# synap-gateway — Zero-JS web console (`std::ui`, UI-002)

`synap-gateway` serves a hardened HTML5/SVG console written with Helios
v4.23.0 `std::ui` primitives, without deleting or changing the legacy static
SPA routes (`/`, `/voice`, `/static/*`).

## Routes

| Method | Path | Response |
|---|---|---|
| `GET` | `/ui` | `200 text/html` console page with `std::ui::ui_security_headers()` |
| `GET` | `/console` | alias of `/ui` |
| `GET` | `/ui/stream` | `200 text/event-stream` with `std::ui::ui_sse_headers()` and one finite initial `hl-patch` event (`ui_sse_patch`) |

Existing routes (`/health`, `/api/cluster/status`, `/api/sensory/*`, `/v1/*`,
`/static/*`, `/`) are unchanged.

## Console content (`ui.hl`)

- `render_console_page(status_json, backend, model, active_universes)` builds
  the page with `ui_zero_js_shell`, `ui_zero_js_tabs`, `ui_zero_js_drawer`,
  `ui_zero_js_popover`, `ui_zero_js_theme_toggle`, `ui_live_region`,
  `ui_card`, `ui_status_badge`, `ui_table`, `ui_gauge` (32k context/budget
  gauges), `ui_sparkline`, `ui_command_palette`, and `ui_canvas_svg` with
  `ui_flow_edge` for the Synap 4-zone / Z3 cognitive graph topology.
- `render_status_sse_patch(status_json)` returns a `ui_sse_patch` frame for the
  `cluster-live` region; untrusted fields are passed through `ui_escape`.
- `render_status_sse_event(status_json)` exposes the same summary as a
  `ui_sse_event`.
- `security_header_lines()` / `sse_header_lines()` convert the map returned by
  `ui_security_headers()` / `ui_sse_headers()` (read via `std::map::keys` and
  `std::map::get_text`) into `Name: value` lines for the gateway `Reply`.

## std::ui quirks handled

- `ui_security_headers()` and `ui_sse_headers()` return the platform map
  encoding, not a plain header list.
- `ui_table` expects `rows_json` as a JSON array of cell arrays
  (`[["a","b"], ...]`), not an array of objects.
- `ui_canvas_svg` requires SVG markup that starts with `<svg`; script/event
  attributes inside the payload are rejected.
- `ui_zero_js_shell` and `ui_zero_js_tabs` HTML-escape their entire body when
  it contains a `<script>` tag. Trusted markup emitted by `ui_canvas_svg` and
  `ui_live_region` (which carry inline scripts) is therefore injected after
  the shell renders, through plain-text placeholders.
- `ui_sse_patch` rejects a fragment containing a raw `<script>` tag; escaping
  untrusted fields with `ui_escape` keeps the patch valid.
- `ui_status_badge` maps only `ok` / `warn` / `crit` to tones; other states
  fall back to the muted tone.
- `helios test` discovers `fn test_*() -> Boolean` and requires single-return
  non-void functions; lists are reference values, so each builder mutates its
  own freshly created list.
