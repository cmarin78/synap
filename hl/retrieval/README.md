# Helios retrieval stack (Wave 2B)

Pure-Helios port of Synap's retrieval scoring contracts. It mirrors
`src/retrieval/text.py`, `src/retrieval/stack.py`,
`src/retrieval/reranker.py` and the cosine/ranking math of
`src/storage/vector_index.py`.

## Modules

| File | Contract |
| :--- | :--- |
| `text.hl` | Accent folding, lowercase normalization, `[A-Za-z0-9_]+` tokenization, the reranker `[0-9a-z]+` tokenizer with light stemmer, English/Spanish stopword sets and the stack lexical-guard overlap test. |
| `lexical.hl` | Exact hybrid lexical score: pool BM25 (`k1=1.5`, `b=0.75`, weight `0.55`), character 3-gram Jaccard (`0.25`) and distinct query-term coverage (`0.20`). Deterministic ranking (score desc, index asc) and roaring-bitmap candidate filtering via `std::search::bitmap_*`. |
| `vector.hl` | Dot product, L2 norm, L2 normalization, clamped cosine similarity (`[-1, 1]`) and deterministic top-k selection. Dimension mismatches fail with `Result<..., Text>`. |
| `reranker.hl` | Deterministic lexical cross-encoder fallback (same hybrid score), `rerank_indices`/`rerank_texts`/`rerank_scored`, document field flattening and the typed `onnx_reranker_status` / `onnx_reranker_probe` using `std::onnx`. |
| `stack.hl` | Reciprocal Rank Fusion over `lexical`, `vector` and `rerank` sources (`1 / (k + rank)`, default `k = 60`), deterministic tie-breaking (score desc, id asc) and per-source provenance (`source`, `rank`, raw `score`, `rrf`). Includes `hybrid_retrieve` and the stack lexical guard. |

## Standard-library findings (observed with the installed `helios` v4.22.0)

The workspace binary reports **v4.22.0**, while the task named **v4.21.0**.
The APIs below were checked with `helios doc` against the installed binary;
version drift should be re-checked against the v4.21.0 binary if one is
restored.

- **`std::search`** — exposes roaring bitmap primitives
  (`bitmap_new/add/contains/cardinality/and/or/xor`) and an inverted index
  (`index_new/add/query/filter`) with BM25. The roaring bitmap primitives are
  used for candidate filtering. The inverted index is not used: its tokenizer
  and BM25 parameters are not configurable to match Synap's stemmed tokenizer
  and whole-pool BM25/Jaccard/coverage contract.
- **`std::onnx`** — exposes model loading/introspection (`read_file`,
  `from_bytes`, `input_names`, `output_names`, `input_shape`, `summary`,
  `run`, `run_named`), int8 handles and `onnx_check_compat(path)`. The probe
  uses `onnx_check_compat` (plus `std::filesystem::exists`) and returns a
  typed `OnnxRerankerStatus`. **Gap:** there is no tokenizer loader (WordPiece
  / `tokenizer.json`) and no pair-encoding/tensor bridge in the pure-Helios
  stdlib, so cross-encoder inference is not implemented or faked. The
  reranker always scores with the deterministic lexical fallback and reports
  `backend: "lexical"`; `available` only states whether the ONNX graph file
  exists and passes compatibility probing.
- **`std::vector`** — provides `norm`, `dot`, `scale`, `cross`, `angle`.
  `vector.hl` validates dimensions before calling `dot`/`norm`/`scale`
  because the stdlib kernels panic or are undefined on mismatched lengths.
- **`std::matrix`** — inspected; no matrix primitive is needed for this
  retrieval surface.
- **`std::text`** — has `remove_stopwords`, `stem_porter`, `ngrams`,
  `tfidf_*` and `cosine_similarity`, but no Unicode normalization/NFKD and
  its stemmer/stopwords differ from Synap's. `text.hl` therefore folds common
  Latin diacritics explicitly and mirrors Synap's two tokenizers/stemmer.
- **Effects** — ONNX probing and filesystem discovery require `with fs`
  (and `with sys` for `~` expansion); scoring and tests of pure math are
  effect-free.

## Checks

```bash
./scripts/check_helios.sh
helios test hl/retrieval/text.hl
helios test hl/retrieval/lexical.hl
helios test hl/retrieval/vector.hl
helios test hl/retrieval/reranker.hl
helios test hl/retrieval/stack.hl
```

Current test totals: 9 (`text`), 6 (`lexical`), 6 (`vector`), 6 (`reranker`),
7 (`stack`) — 34 tests.
