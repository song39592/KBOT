# MiniLM page reranker for Notes V10

Notes V10 uses this [MS MARCO cross-encoder](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2) to score question and page pairs locally. The folder keeps the original name expected by the application.

The six inference files are unmodified copies from [revision `233902d25c440f23af6f7d6e94d2946bac0bee0a`](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2/tree/233902d25c440f23af6f7d6e94d2946bac0bee0a), distributed under the [Apache License 2.0](LICENSE).

Run `git lfs pull` before building or starting the application. Run `python scripts/prepare_notes_v10.py` in the application directory to verify the weight, tokenizer, vocabulary and configuration files offline.
