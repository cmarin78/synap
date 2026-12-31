# hl/workspace — pure Helios workspace filter and indexer

Port of the pure contracts of `src/workspace/` (`indexing/constants.py`,
`indexing/parsing.py`, `indexing/ingestion.py`, `indexing/query.py`) to Helios
v4.22.0.

## Modules

- `filter.hl` — extension sets (CODE 21, TABULAR 3, JSON 3, TEXT 12, PDF 1),
  ignored directories, transient clone dirs, runtime prefixes, hidden
  component checks, `normalize_rel_path` traversal guards (rejects absolute
  paths, backslashes, drive/scheme prefixes, empty/`.`/`..` segments),
  `validate_workspace_path` (hidden, runtime, ignored dir, modality, negative
  size, max-size with 10 MiB default) and `is_test_path`. Pure path/size
  evaluation.
- `indexer.hl` — sliding-window line chunking mirroring `_build_line_chunks`
  (1400 chars, 4-line overlap, heading split after 300 chars, 60-chunk cap),
  symbol-aware code chunk headers (`build_symbol_chunks`) with oversized
  `(part N)` splitting and 100-chunk cap, deterministic 31-bit document IDs
  (BLAKE3 of `path:start-end`, pinned), numbered line-range inspection
  (`inspect_lines` / `inspect_text`, 150-line ceiling, `L0001: ` format),
  tokenization, `std::search` roaring-bitmap candidate filters
  (`candidate_bitmap`, `bitmap_ids`, `bitmap_count`, and/or/contains) and
  BM25 keyword index helpers (`keyword_index`, `keyword_query_ids`,
  `keyword_query_chunks`, `keyword_query_indices`).

## Helios v4.22.0 findings

- `std::filesystem` provides `exists`, `read_text`, `write_text`,
  `list_dir`, `read_lines`, `file_size`, `read_bytes_range`, `mkdir_all`,
  `rename`, `remove_file` and PDF/DOCX/XLSX extractors. These modules stay
  pure and take paths/contents from the caller; `std::filesystem` is left to
  the effectful driver and is not called here.
- `std::search` roaring bitmaps work across chunk boundaries (65 536-value
  chunks; ids like 70000 are preserved). `index_query(index, query, limit)`
  returns 1-based document ids (case-insensitive terms, BM25-ranked), and
  `index_filter` returns a bitmap handle string (`hlbm-…`). There is no index
  deletion/re-scoring API and no tokenizer control, so 1-based positions are
  used as document ids and mapped back to chunks explicitly.
- `std::crypto::blake3(text)` returns a 64-char hex digest directly (not a
  `Result`), which feeds the deterministic document ID hash.
- `std::regex` powers extension detection (`\.[^.]+$`), heading checks and
  tokenization (`[^a-z0-9]+`); `std::text::length` counts UTF-8 bytes.
- `std::list::repeat(count, value)` is convenient for bounded chunk tests.

## Gaps

- No filesystem traversal, cache persistence, DuckDB tabular profiling, PDF
  parsing or Python AST extraction; those remain in the effectful layer.
- Code chunks implement symbol spans and oversized-line splitting but not the
  full relation-aware preamble/gap/class-method breadcrumb grouping.
- The src extension sets omit `.hl`; parity is kept intentionally (Helios
  sources are skipped unless the src sets are extended).
- Tokenization lowercases without accent folding; callers may fold first.
