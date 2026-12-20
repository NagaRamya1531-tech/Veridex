# ADR 0010 · Exact retrieval on visible points

M08 publishes a collection per embedding set with raw hashed term counts
and mock dense vectors. A sparse dot product would miss length normalization
and collection frequency. Scoring collections independently would give a
different IDF scale to each document. Use the visible corpus as the BM25
population, with k1=1.2, b=0.75, positive log IDF and unique query terms.
Reuse M08 tokenization, including punctuation and its hash collision risk.

For this local baseline, use M08 filtered IDs and verify the full ordered
point checksum before exact dot products or lexical ranking. Require a
single dense profile. RRF sums reciprocal one-based ranks with offset 60
across up to 20 results per channel, breaking ties by ID. The default
output limit is 10. This avoids calibrating unrelated score scales.
Depth remains configurable. The small experiment cannot establish the
optimal depth or ANN recall.

Use an app connection and authenticated actor. The corpus argument can
only narrow PostgreSQL RLS visibility. Require READ COMMITTED and repeat
the active publication query after ranking. Drop the entire result on a
scope change, even if the changed document was outside the top ten.
Hits contain IDs and scores only. Consumers must reauthorize when fetching
evidence because access can change after return.

Scanning all visible vectors costs memory and time linear in visible vector
bytes. Before scaling, compare filtered indexed candidates with this exact
reference. M08 only permits fake embeddings. Keep learned local LSA in a
separate evaluation process, fitted per access scope. A new production
provider requires compatible publication and reindexing.
