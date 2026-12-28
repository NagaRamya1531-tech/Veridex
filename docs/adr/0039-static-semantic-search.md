# 0039 · Keep a measured hybrid option

The bounded public corpus permits exact in-memory search over verified
passages. Potion 2M provides real 64-dimensional static embeddings within
the existing CPU allocation. Pool at most 512 English wordpieces from the
first 8192 characters, with ASCII folding and punctuation removal. This
application-specific tokenizer is not an exact Model2Vec implementation.
Use BM25 alongside dense cosine ranking with reciprocal rank fusion at k=60.
An unknown-token query can still use lexical matches. The current corpus
does not justify persisting another Qdrant collection or changing M19's
frozen provider dependencies. Revisit the cost of re-encoding before
extending this design to large corpora.

Use only the pinned MIT-licensed [MinishLab artifacts](https://huggingface.co/minishlab/potion-base-2M)
by Stephan Tulkens and Thomas van Dongen. Reject drift before decoding.
The development comparison in M39 favors default lexical retrieval.
