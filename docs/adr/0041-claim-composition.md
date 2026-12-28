# 0041 · Compose answers from verified lines

Use Groq to plan an ordered response with one focal fact per source, retaining
supporting lines and qualifications. The backend takes all released words
from verified source passages, with one citation per claim. It reconstructs
the full response after checking access and validates claim order and exact
document identity. Reject invalid selections rather than showing partial
output. Preserve the previous text field for existing clients.

A fluent free-form response would need a separate entailment verifier for
each statement. Verbatim composition prevents novel model-authored numbers
or clauses from reaching a user, but the model can still misunderstand a
question or omit a necessary qualification. Multiple selected lines may
contain several facts. Do not claim semantic completeness from citation
validity. Keep the existing private path and consent boundary.
