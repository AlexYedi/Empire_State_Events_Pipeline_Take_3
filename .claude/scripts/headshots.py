#!/usr/bin/env python3
r"""Speaker headshots for the Event page (/event-deep-research, Steps 2.6 and 4).

Alex wants a face next to every name on the Event page so he can spot speakers in the room. person-researcher
returns candidate photos (`headshots`: person, image_url, source_page). A model can misread a page or invent a URL,
and a wrong face is worse than none, so code checks every candidate before it reaches Notion:

  verify  — keep a candidate only if
            * image_url is https and not a signed, expiring link (LinkedIn media.licdn.com, S3/CloudFront signatures,
              an `e=`/`exp=`/`Expires=` query): a dead image on a page Alex revisits is a silent gap;
            * source_page (fetched here, not by a model) names the person (surname) AND carries the image
              (its URL or its file name appears in the HTML), so the photo sits on a page that says who it is;
            * image_url itself answers 200 with Content-Type image/*.
            Candidates from an existing People record (`from_record: true`, the page icon read at Step 1.5b) skip the
            source-page test: the record already ties the face to the person; the image must still load.
  insert  — put `![Name](image_url)` under each verified person's line in the Scan head's People at-a-glance
            (the `#### Name …` heading or the `**Name**` line). Idempotent: a URL already present is not added again.

  python3 .claude/scripts/headshots.py verify <candidates.json> --out <verified.json>
  python3 .claude/scripts/headshots.py insert <scan_head.md> <verified.json> --out <scan_head.with-photos.md>
  python3 .claude/scripts/headshots.py --selftest

candidates.json: [{"person": "...", "image_url": "https://...", "source_page": "https://...", "from_record": false}]
verified.json:   {"verified": {"<person>": {"image_url", "source_page"}}, "rejected": [{"person", "image_url", "why"}]}
Exit 0 = ran (rejections are normal and listed), 2 = could not run. Never pick a photo from a name or an image
search alone, never generate or alter one. Pronouns are never read from a photo (YED-292).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (compatible; esep-headshot-check/1.0)"
TIMEOUT = 15
MAX_HTML = 3_000_000
SIGNED_HOSTS = ("media.licdn.com", "media-exp1.licdn.com", "media-exp2.licdn.com")
SIGNED_QUERY = re.compile(r"(?:^|&)(?:e|exp|expires|x-amz-expires|x-amz-signature|signature|key-pair-id)=",
                          re.I)


def url_problem(url: str) -> str | None:
    """Static checks on an image URL. None = fine."""
    try:
        u = urllib.parse.urlsplit(url or "")
    except ValueError:
        return "not a URL"
    if u.scheme != "https" or not u.netloc:
        return "not an https URL"
    host = u.netloc.lower()
    if host in SIGNED_HOSTS or host.endswith(".licdn.com"):
        return "LinkedIn image links are signed and expire; use the event, company or personal page photo"
    if SIGNED_QUERY.search(u.query or ""):
        return "signed or expiring link (query carries an expiry or signature)"
    return None


def surname(person: str) -> str:
    parts = [p for p in re.split(r"\s+", (person or "").strip()) if p]
    parts = [p for p in parts if p.rstrip(".").lower() not in {"jr", "sr", "ii", "iii", "iv", "phd", "md"}]
    return parts[-1].strip(",.") if parts else ""


def page_carries(html: str, person: str, image_url: str) -> str | None:
    """None if the page names the person and carries the image; else the reason."""
    low = html.lower()
    sn = surname(person).lower()
    if not sn or sn not in low:
        return f"source page does not name {person!r}"
    path = urllib.parse.urlsplit(image_url).path
    base = path.rsplit("/", 1)[-1]
    variants = {image_url, image_url.replace("&", "&amp;"), path}
    if len(base) >= 8:
        variants.add(base)
    if not any(v and v.lower() in low for v in variants):
        return "image not found on the source page (the photo must sit on a page that names the person)"
    return None


def http_get(url: str, limit: int) -> tuple[int, str, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 (https only, checked above)
        return r.status, r.headers.get("Content-Type", ""), r.read(limit)


def verify(cands: list[dict], get=http_get) -> dict:
    verified, rejected = {}, []
    for c in cands:
        person, url, src = c.get("person", ""), c.get("image_url", ""), c.get("source_page", "")

        def no(why):
            rejected.append({"person": person, "image_url": url, "why": why})
        if not person or not url:
            no("missing person or image_url")
            continue
        if person in verified:
            no("already have a verified photo for this person")
            continue
        p = url_problem(url)
        if p:
            no(p)
            continue
        if not c.get("from_record"):
            if not src or urllib.parse.urlsplit(src).scheme not in ("http", "https"):
                no("no source_page: a photo needs the page that names the person")
                continue
            try:
                _, _, body = get(src, MAX_HTML)
            except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
                no(f"source page fetch failed: {e}")
                continue
            p = page_carries(body.decode("utf-8", "replace"), person, url)
            if p:
                no(p)
                continue
        try:
            status, ctype, _ = get(url, 2048)
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
            no(f"image fetch failed: {e}")
            continue
        if status != 200 or not ctype.lower().startswith("image/"):
            no(f"image URL answered {status} {ctype or 'no content-type'}, not an image")
            continue
        verified[person] = {"image_url": url, "source_page": src}
    return {"verified": verified, "rejected": rejected}


def insert(scan_head: str, verified: dict) -> tuple[str, list[str]]:
    """Add `![Name](url)` under each person's line. Returns (text, names not found in the head)."""
    lines = scan_head.split("\n")
    missing = []
    for person, v in verified.items():
        url = v["image_url"]
        if url in scan_head:
            continue
        pat = re.compile(r"^\s*(?:#{2,5}\s+|\*\*)\s*" + re.escape(person) + r"\b", re.I)
        idx = next((i for i, ln in enumerate(lines) if pat.match(ln)), None)
        if idx is None:
            missing.append(person)
            continue
        lines[idx + 1:idx + 1] = ["", f"![{person}]({url})", ""]
    return "\n".join(lines), missing


def selftest() -> int:
    checks = []

    def ok(name, cond):
        checks.append((name, bool(cond)))

    ok("url: http refused", url_problem("http://x.example/a.jpg"))
    ok("url: LinkedIn media refused", "LinkedIn" in (url_problem(
        "https://media.licdn.com/dms/image/v2/x/profile.jpg?e=1767225600&v=beta&t=abc") or ""))
    ok("url: S3 signed refused", url_problem("https://b.example/a.jpg?X-Amz-Expires=300&X-Amz-Signature=z"))
    ok("url: plain https passes", url_problem("https://images.lumacdn.com/avatars/ab/cd.png") is None)
    ok("surname: suffix dropped", surname("Pat Lee Jr.") == "Lee")

    html = '<div><img src="https://cdn.example/team/pat-lee-2026.jpg"><h3>Pat Lee</h3></div>'
    pages = {"https://event.example/speakers": html}

    def fake_get(url, limit):
        if url in pages:
            return 200, "text/html", pages[url].encode()
        if url.endswith(".jpg") or url.endswith(".png"):
            return 200, "image/jpeg", b"\xff\xd8"
        if url.endswith(".html"):
            return 200, "text/html", b"<html>"
        raise urllib.error.URLError("unreachable")

    good = {"person": "Pat Lee", "image_url": "https://cdn.example/team/pat-lee-2026.jpg",
            "source_page": "https://event.example/speakers"}
    r = verify([good], fake_get)
    ok("verify: photo on a page naming the person passes", "Pat Lee" in r["verified"])
    r = verify([dict(good, person="Sam Ortiz")], fake_get)
    ok("verify: page that does not name the person refused", r["rejected"] and "does not name" in r["rejected"][0]["why"])
    r = verify([dict(good, image_url="https://cdn.example/other/someone-else.jpg")], fake_get)
    ok("verify: image absent from the source page refused", r["rejected"] and "not found" in r["rejected"][0]["why"])
    r = verify([dict(good, source_page="")], fake_get)
    ok("verify: no source page refused", r["rejected"] and "source_page" in r["rejected"][0]["why"])
    r = verify([{"person": "Pat Lee", "image_url": "https://cdn.example/x/notimage.html",
                 "source_page": "", "from_record": True}], fake_get)
    ok("verify: URL that is not an image refused", r["rejected"] and "not an image" in r["rejected"][0]["why"])
    r = verify([{"person": "Pat Lee", "image_url": "https://cdn.example/rec/pl.png", "from_record": True}], fake_get)
    ok("verify: record icon skips the page test but must load", "Pat Lee" in r["verified"])
    r = verify([good, dict(good, image_url="https://cdn.example/team/pat-lee-2026b.jpg")], fake_get)
    ok("verify: one photo per person", len(r["verified"]) == 1 and len(r["rejected"]) == 1)
    r = verify([dict(good, source_page="https://down.example/")], fake_get)
    ok("verify: unreachable source page refused", r["rejected"] and "fetch failed" in r["rejected"][0]["why"])

    head = ("## People at-a-glance\n#### Pat Lee — CTO, Acme (speaker)\n- *Who:* x\n\n"
            "**Sam Ortiz**\n- Pronouns: unstated\n")
    v = {"Pat Lee": {"image_url": "https://cdn.example/p.jpg"}, "Sam Ortiz": {"image_url": "https://cdn.example/s.jpg"},
         "Nobody Here": {"image_url": "https://cdn.example/n.jpg"}}
    out, missing = insert(head, v)
    ok("insert: image right under the #### heading",
       "#### Pat Lee — CTO, Acme (speaker)\n\n![Pat Lee](https://cdn.example/p.jpg)\n" in out)
    ok("insert: image right under the **Name** line", "**Sam Ortiz**\n\n![Sam Ortiz](https://cdn.example/s.jpg)\n" in out)
    ok("insert: a name not in the head is reported", missing == ["Nobody Here"])
    out2, _ = insert(out, v)
    ok("insert: idempotent", out2.count("https://cdn.example/p.jpg") == 1)

    fails = [n for n, c in checks if not c]
    for n in fails:
        print(f"FAIL {n}")
    print(f"selftest: {len(checks) - len(fails)}/{len(checks)} headshot cases pass")
    return 1 if fails else 0


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("candidates")
    v.add_argument("--out", required=True)
    i = sub.add_parser("insert")
    i.add_argument("scan_head")
    i.add_argument("verified")
    i.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        if a.cmd == "verify":
            cands = json.loads(Path(a.candidates).read_text())
            if not isinstance(cands, list):
                raise ValueError("candidates must be a JSON list")
            res = verify(cands)
            Path(a.out).write_text(json.dumps(res, indent=2) + "\n")
            print(f"headshots: {len(res['verified'])} verified, {len(res['rejected'])} rejected")
            for r in res["rejected"]:
                print(f"  rejected {r['person']}: {r['why']}")
        else:
            res = json.loads(Path(a.verified).read_text())
            text, missing = insert(Path(a.scan_head).read_text(), res.get("verified", {}))
            Path(a.out).write_text(text)
            print(f"headshots: inserted {len(res.get('verified', {})) - len(missing)}; "
                  f"not found in the Scan head: {', '.join(missing) or 'none'}")
    except (OSError, ValueError) as e:
        print(f"headshots: could not run: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
