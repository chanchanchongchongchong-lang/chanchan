# RAG Retrieval & Reranking Evaluation Draft (V1.2 Universal Demo)

After upgrading retrieval to `top_k = 5` with `bge-reranker-v2` on `chunk_size = 512`, our offline evaluation benchmark shows:

1. **Legitimate Half-ULP rounding (PASS)**: Overall answer accuracy reached 0.91<!--@expcite:rag.accuracy--> across the held-out QA split.
2. **Stale metric left over from v1 `top_k = 3`, `reranker = none` run (VALUE_MISMATCH + automatic historical attribution)**: Token F1 was still reported as 0.842<!--@expcite:rag.f1--> from the previous baseline run.
3. **Manual transcription typo (+1 ULP, VALUE_MISMATCH)**: Retrieval MRR@5 was mistyped as 0.8463<!--@expcite:rag.mrr_at_5--> instead of `0.8462`.
4. **Unanchored claim (WARNING under default, ERROR under `--strict`)**: An informal note claimed memory usage dropped by 18.45 GB without any provenance anchor.
