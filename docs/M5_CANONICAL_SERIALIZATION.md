# M5 canonical serialization

This is a restricted JSON profile, not a claim of RFC 8785 JCS compliance. Canonical bytes are UTF-8 of sorted-key, compact, ASCII-escaped JSON. Strings and keys must already be Unicode NFC. Duplicate keys, floats, NaN/infinity, non-string object keys and unsupported types are rejected. Arrays retain order. Booleans are not accepted where a monetary decimal string is required.

Typed financial values use exact minimal fixed decimal strings; binary floating point never participates in finance. Existing signed M1 decimal formats (including fixed precision) and original signed timestamp spellings are preserved exactly. Original binding snapshots and SQL JSON remain available for checking the original digest; they are not silently rewritten.

Typed new timestamps serialize to aware UTC ISO strings ending Z. Financial/lifecycle comparisons parse aware instants, normalize UTC semantically, and support offsets and fractional seconds. Effective time is inclusive and expiry exclusive. Changing a signed timestamp to an equivalent spelling changes its signed bytes and therefore invalidates its original signature.

Record hash = SHA256(ASCII MANDATE-OS-AUDIT-v1 followed by NUL || 32-byte previous hash || 8-byte big-endian canonical-body byte length || canonical body). Checkpoint signing bytes = ASCII MANDATE-OS-CHECKPOINT-v1 followed by NUL || canonical checkpoint body.

Tests cover ordering, whitespace, decimal equivalence, duplicate keys, invalid numeric values, Unicode normalization, offsets, fractional times, half-open expiry and signed alias mutations. A pretty/reordered flagship bundle verifies with the original checkpoint: results/m5/metamorphic/verification.json.

Repeated exports of an unchanged tail with the same explicitly supplied checkpoint clock are byte deterministic. A default export uses a new actual checkpoint creation time, so checkpoint bytes may legitimately change. Repeated verification gives identical logical results after excluding timing fields.
