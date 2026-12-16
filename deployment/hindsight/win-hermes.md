## Canonical append when the installed bridge exposes it

Inspect the active MCP schema before writing: the canonical-append bridge uses
`addition`, `source_ref`, `expected_sha256` and `operation_id`, not the generic
`content`/`metadata` example above. Recall in the explicitly authorized bank,
then read the existing document by exact ID and compare its full original to
the source evidence. Reference already covered facts; submit only the sourced
substantive gap to the same ID using the returned `original_sha256` as
`expected_sha256` and one stable operation UUID. Cross-bank reads are not write
permission. Follow the original operation to a terminal state, then re-read
the exact document to check the prior original, appended evidence and digest.
When reporting an independently verified digest, hash UTF-8 `original_text`
directly from the complete structured response, without trimming, normalizing
line endings or transcribing a preview. If the MCP call surface cannot pass its complete structured result to a hashing tool, read only the exact `get_document` tool result from the current session's authorized local transcript (read-only; filter by session, tool and target, and by position before or after the write). Decode the structured result and check the returned bank and document ID before hashing; never copy rendered text by hand. On Hermes, the canonical `$HERMES_HOME/state.db` can be opened read-only: filter `messages` by `$HERMES_SESSION_ID`, `role='tool'`, exact tool name and the relevant message ID. If `content` has an `untrusted_tool_result` wrapper, decode its JSON payload and then the nested `result` string; hash the decoded `original_text`, not the wrapper. For an append, compare the before and after originals as well as the submitted addition. If only a preview is available, report the returned hash without claiming byte-level verification. When retaining a
file, compare the attachment bytes separately: canonical append can omit a
terminal newline even when all substantive text survives. State the exact
difference rather than reporting byte-for-byte identity.
