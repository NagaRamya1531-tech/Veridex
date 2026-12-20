# ADR 0008 · Private embedding artifacts

M7 offline uses the immutable M6 chunk set and a fingerprinted
configuration to produce a manifest and little-endian float32 vectors.
The manifest has one ordered record per chunk and hashes for the exact
input, each vector and the binary payload. PostgreSQL stores both parts
in a single, bounded artifact transaction, and records a checksum of
the manifest bytes followed by the vector bytes. Keeping both parts
in PostgreSQL makes publication atomic without adding infrastructure.

The model, dimensions and representation are part of the configuration.
Fake and live model namespaces are distinct. The fake is useful for
testing repeatability, batching and publication. It cannot measure
semantic behavior. The OpenAI SDK sits behind the provider interface
and is exercised by an in-memory mock. The local worker only accepts
fake configurations, including at the database request gate.

Provider retry logic is separate from job recovery. Recheck eligibility
before dispatch. A timed-out request can have consumed tokens, so
unconfirmed tokens are accounted separately. Missing or invalid usage
counts leave the attempted batch unconfirmed. A deterministic fingerprint
supports local bookkeeping and replay checks. Live dispatch, approval
records for a named destination, durable spend reservation, and
provider reconciliation require separate authorization.

### Replay and provider validation

Successful replay requires the stored manifest and payload to match
the submitted bytes. Comparing only a caller-supplied digest could
acknowledge changed data. This adds a bounded read on replay. The
provider boundary rejects boolean indices and coordinates because
Python treats booleans as integers. The adapter reads JSON from the
SDK's raw HTTP response. SDK model conversion can otherwise turn a
Boolean into a valid-looking float before the engine sees it. A malformed SDK response terminates
the attempt without including the provider payload in the error message.
