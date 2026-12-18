# Repository overlay

Rules for this repository, from CLAUDE.md section 4. A diff that breaks one is a blocking
`invariant` finding.

- Email addresses and phone numbers never enter the Supabase spine or any committed file.
- Every spine write goes through `.claude/scripts/spine_client.py`. No hand-rolled HTTP calls,
  curl, or SQL DML against Supabase anywhere else.
- No code adds Supabase write access through MCP; MCP is used read-only.
- Only the `notion-writer` agent writes to Notion, from a parent-written, schema-checked payload.
- No agent that reads untrusted text (web pages, transcripts, inbox content) is given write tools.
- `.env`, `me-model.md`, `target-companies.md` and inbox allow/deny lists are never added to git.
- Every script in `.claude/scripts/` that has a `--selftest` keeps it; selftests are not deleted
  or weakened to make a change pass.

## Decided: do not flag

Alex has already ruled on each item below. A diff that matches one is not an `invariant`
or `security` finding. Flag it only if it goes beyond what the entry describes. Each entry
names its Linear decision. Adding or widening an entry is a T2 change that Alex reviews.

- **Test-only addresses.** Selftests and fixtures may contain email addresses at reserved
  test domains (`example.com`, `example.org`, `example.net`, `*.test`, RFC 2606), and public
  newsletter sender addresses (for example `name@substack.com`) inside test strings that
  exercise a PII filter. These are test inputs, not personal data in the spine. Still block
  on a real person's address or phone number anywhere. (YED-563 gate read-out, 6 Dec)
- **The Gemini/Codex seat gate refuses only email and phone.** `second_opinion.py` and
  `council.py` were narrowed on purpose: nothing is private or off the record, and the gate
  stops only email addresses and phone numbers. Don't flag removing other privacy filters
  from that path, or parameters kept and ignored for older callers. Still block if the
  email or phone check itself weakens. (YED-545, YED-543; decided 27 Nov and 2 Dec)
- **Reviewed SQL files are not spine writes.** One-off SQL in `supabase/datafix/` and
  `supabase/migrations/` is applied by Alex through the dashboard after a twin rehearsal
  (CLAUDE.md invariant 2), so it is not a hand-rolled write that skips `spine_client.py`.
  Still block if it writes an email or phone column, or runs an `update`/`delete` without
  a `where` clause. (YED-376, YED-563 read-out)
- **Tier trigger strings are not secrets.** Strings like `SUPABASE_`, `service_role` and
  `pii_` in `.github/factory-tiers.json` are the tier rule's match list, not credentials.
  (YED-563 read-out)
