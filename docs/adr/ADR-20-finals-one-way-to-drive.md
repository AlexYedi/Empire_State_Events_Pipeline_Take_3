# ADR-20: No live sync between machines; finals go one way into Google Drive, write-once

**Status:** **Proposed 2026-12-18.** Alex decided it in YED-621 ("go with no live sync"). It becomes Accepted when he merges the build.
**Supersedes, once one phone → mini → Drive → laptop run is verified:** the laptop → mini rsync and hard-link transport for private inputs (YED-395, YED-411 steps 2 and 6) as a path for *content*, and content PRs as a way to move finals between machines. The legacy pieces stay running until that run; their removal is its own PR. Closes the Unison question (YED-478).

## Context

The laptop is the canonical device: Alex posts from it. Remote Control sessions started from the phone run on the mini, each in its own git worktree, so every carousel and post-event output they render stays on the mini. On 18 Dec the harvest found 37 Event Content files (134 MB) and 198 post-event state files existing only on the mini. Every earlier fix moved data in the other direction (laptop → mini) or by PR.

The null baseline: without this, 0 finals rendered on the mini reach the laptop unless a session remembers to open a content PR.

Options weighed (three-model council plus `cto-principal-architect`, transcript in `.claude/.state/alt/council-20261218-100654/`):

| Option | For | Against |
|---|---|---|
| **No live sync; per-run folders; finals copied one way (chosen)** | Two machines never write the same file, so nothing can be clobbered or conflict. Drive already reaches the laptop, the mini and the phone (event media has lived there since 10 Dec). No new daemon. | Working files (drafts mid-run) stay on the machine that ran. Finals only. |
| Syncthing shared folder | Feels seamless; live. | Conflict copies when both Macs touch one event; another daemon to monitor; Macs only. |
| Drive as a live shared root | One place. | Same concurrency problem as Syncthing, with Drive's slower, opaque sync. |

A probe on 18 Dec showed a launchd-started process on the mini can write to `~/Library/CloudStorage/GoogleDrive-…/My Drive` (`~/Documents` is TCC-blocked for launchd; Drive is not).

## Decision

1. **Every run writes in its own checkout or worktree.** Nothing reads another machine's working folder.
2. **Finals are copied one way into `My Drive/ESEP Finals/<event folder>/<UTC stamp>-<host>/`**, with a `MANIFEST.json` (sha256, bytes, source path, host, git sha). The folder is created with `exist_ok=False`: a publish never overwrites, merges or deletes. A rerender makes a new folder; the newest stamp is the current final.
3. **`render_carousel.py` publishes automatically** after every passing render of a file inside `Event Content/<event>/` (the HTML, PDF, preview PNG and X PNGs). A failed publish fails the render (`ok: false`), because a final stuck on one machine is the failure this exists to prevent. `ESEP_PUBLISH=off` opts out explicitly (tests, scratch).
4. **Other finals** (post-event debrief pages, Stack Cards) are published with `publish_finals.py <file>... [--event NAME]`. It takes named files only: no folders (a sweep would pick up recordings and vendor decks), no symlinks, final types only (pdf, html, png, jpg, svg, gif, webp), unique names, one event per call, and an event name that cannot leave the root. Files are staged in `.partial-<stamp>-<host>` and renamed into place only after every hash checks.
5. **The finals root** is `$ESEP_FINALS_ROOT`, else the one Google Drive account under `~/Library/CloudStorage`. Zero or several accounts is an error, never a guess. The script never creates the root: on 18 Dec the laptop and the mini each created `ESEP Finals` 13 s apart, Drive kept two same-named folders, and each machine saw only its own. The root is created once, in Drive, and a machine that cannot see it yet fails.
6. **The laptop files arriving finals into `Event Content/<event>/`** (Alex, 20 Dec). `ingest_finals.py` copies each complete publish from another host into the main checkout's `Event Content/<event>/`: complete means every file in its `MANIFEST.json` is present with a matching sha256 (otherwise PENDING, retried next run). It copies and never moves: the Drive folder stays the write-once record and the phone's copy. A same-named file with the same hash is left alone; a different one is never overwritten, and the incoming file goes to `from-<stamp>-<host>/` with a CONFLICT in the report. Own-host publishes are skipped; each publish is ingested once (ledger `.claude/.state/finals-ingested.json`). `/freshen` runs it on the laptop. It is not a launchd job, because launchd cannot write under `~/Documents` (TCC), so finals land when the next laptop session starts.
7. **Notion stays the system of record for copy** (drafts, variants); GitHub for code; Drive for media in (recordings and photos, since 10 Dec) and finals out.

## Consequences

- The laptop gets finals through Drive for desktop, the phone through the Drive app. The laptop's Drive client has to be healthy: on 18 Dec it was backing up all of `~/Documents` (every repo, `node_modules`, worktrees) and was too far behind to download the mini's test publish (YED-621 comment).
- "Published" means "copied into the local Drive mirror", not "uploaded" or "on the laptop". Drive for desktop uploads later, and a stalled client is not visible to this script. The acceptance test is end to end: a phone-started run whose final the laptop can open, checked against the manifest hash.
- `/post-event-content` Step 5.7 no longer commits finals to a content branch: the PR path existed only to move finals off the mini, and Drive does that now.
- Drive holds copies of finals only. Private inputs (`.env`, `me-model.md`) are never published: the collector takes final file types only.
- Disk: each rerender adds one folder (a carousel is ~0.2–1 MB). No pruning in v1.
