#!/usr/bin/env python3
r"""Speaker headshots for the Event page (/event-deep-research, Steps 2.6 and 4).

Alex wants a face next to every name on the Event page so he can spot speakers in the room. person-researcher
returns candidate photos (`headshots`: person, image_url, source_page). A model can misread a page or invent a URL,
and a wrong face is worse than none, so code checks every candidate before it reaches Notion:

  verify  — keep a candidate only if
            * image_url is https and not a signed, expiring link (LinkedIn media.licdn.com, S3/CloudFront signatures,
              an `e=`/`exp=`/`Expires=` query): a dead image on a page Alex revisits is a silent gap;
            * source_page (fetched here, not by a model) has a real <img> element for image_url (same host and path,
              or the same distinctive file name, after resolving src against the page) that is bound to the person:
              its alt/title IS the full name, or its own card (the smallest element around it naming the person)
              names no other candidate and holds no other photo. An alt naming someone else rejects it;
            * image_url itself answers 200 with Content-Type image/*, and the URL it redirects to passes the same
              https/unsigned check (Google X-Goog-*, Azure SAS sig+se, S3, CloudFront, LinkedIn).
            Candidates from an existing People record (`from_record: true`, the page icon read at Step 1.5b) skip the
            source-page test: the record already ties the face to the person; the image must still load.
  insert  — put `![Name](image_url)` under each verified person's line in the Scan head's People at-a-glance
            (the `#### Name — …` heading or the `**Name**` line, name compared whole). Two lines for one person =
            ambiguous, nothing inserted. Idempotent: a URL already present is not added again.

  python3 .claude/scripts/headshots.py verify <candidates.json> --out <verified.json>
  python3 .claude/scripts/headshots.py insert <scan_head.md> <verified.json> --out <scan_head.with-photos.md>
  python3 .claude/scripts/headshots.py --selftest

candidates.json: [{"person": "...", "image_url": "https://...", "source_page": "https://...", "from_record": false}]
verified.json:   {"verified": {"<person>": {"image_url", "source_page"}}, "rejected": [{"person", "image_url", "why"}]}
A malformed candidate (non-string person/image_url/source_page) is rejected on its own; the rest still run.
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
# Query keys that mark a signed or expiring link: generic (e/exp/expires/signature), AWS S3 and CloudFront, Google
# Cloud Storage (V4 X-Goog-*, V2 GoogleAccessId). Compared case-insensitively on parsed keys, never on raw text.
SIGNED_KEYS = {"e", "exp", "expires", "signature", "key-pair-id", "policy", "x-amz-expires", "x-amz-signature",
               "x-amz-credential", "x-goog-signature", "x-goog-expires", "x-goog-credential", "googleaccessid"}


def url_problem(url: str) -> str | None:
    """Static checks on an image URL (also run on the URL a fetch was redirected to). None = fine."""
    if not isinstance(url, str):
        return "not a URL"
    try:
        u = urllib.parse.urlsplit(url)
        host = (u.hostname or "").lower()
        keys = {k.lower() for k, _ in urllib.parse.parse_qsl(u.query, keep_blank_values=True)}
    except ValueError:
        return "not a URL"
    if u.scheme.lower() != "https" or not host:
        return "not an https URL"
    if host in SIGNED_HOSTS or host.endswith(".licdn.com"):
        return "LinkedIn image links are signed and expire; use the event, company or personal page photo"
    if keys & SIGNED_KEYS:
        return "signed or expiring link (query carries an expiry or signature)"
    if "sig" in keys and "se" in keys:
        return "signed or expiring link (Azure SAS: sig with an se expiry)"
    return None


def surname(person: str) -> str:
    parts = [p for p in re.split(r"\s+", (person or "").strip()) if p]
    parts = [p for p in parts if p.rstrip(".").lower() not in {"jr", "sr", "ii", "iii", "iv", "phd", "md"}]
    return parts[-1].strip(",.") if parts else ""


TAGS = re.compile(r"<(script|style|noscript)\b.*?</\1\s*>|<!--.*?-->", re.I | re.S)
ANY_TAG = re.compile(r"<[^>]+>")


def visible(html: str) -> str:
    """Text a reader sees: scripts, styles and comments dropped, tags to spaces, entities decoded."""
    import html as h
    return re.sub(r"\s+", " ", h.unescape(ANY_TAG.sub(" ", TAGS.sub(" ", html))))


def names_person(text: str, person: str) -> bool:
    """Whole-word full-name match (every name part, in order), so 'Li' never matches <li> or 'link'."""
    parts = [re.escape(p) for p in re.split(r"\s+", (person or "").strip()) if p]
    return bool(parts) and re.search(r"(?<!\w)" + r"\W+".join(parts) + r"(?!\w)", text, re.I) is not None


def norm_name(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().casefold()


class Node:
    __slots__ = ("tag", "attrs", "parent", "children")

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent, self.children = tag, attrs, parent, []

    def text(self) -> str:
        return re.sub(r"\s+", " ", "".join(c if isinstance(c, str) else " " + c.text() + " " for c in self.children))


VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIP_TEXT = {"script", "style", "template"}


def parse_html(html: str) -> tuple[Node, list[Node]]:
    """A small element tree (stdlib only) and its <img> elements. An <img> written inside a <script> string is text to
    the parser, not an element, so it never counts. Unclosed tags close when an ancestor closes (forgiving HTML)."""
    from html.parser import HTMLParser
    root, imgs = Node("#root", {}, None), []

    class P(HTMLParser):
        cur = root

        def handle_starttag(self, tag, attrs):
            n = Node(tag, {k.lower(): (v or "") for k, v in attrs}, self.cur)
            self.cur.children.append(n)
            if tag == "img":
                imgs.append(n)
            if tag not in VOID:
                self.cur = n

        def handle_startendtag(self, tag, attrs):
            self.handle_starttag(tag, attrs)
            if tag not in VOID:
                self.cur = self.cur.parent

        def handle_endtag(self, tag):
            n = self.cur
            while n is not root and n.tag != tag:
                n = n.parent
            if n is not root:
                self.cur = n.parent

        def handle_data(self, data):
            if self.cur.tag not in SKIP_TEXT:
                self.cur.children.append(data)

    parser = P(convert_charrefs=True)
    parser.feed(html)
    parser.close()
    return root, imgs


def descendants(n: Node, tag: str) -> list[Node]:
    out = []
    for c in n.children:
        if not isinstance(c, str):
            if c.tag == tag:
                out.append(c)
            out += descendants(c, tag)
    return out


def img_urls(img: Node, page_url: str) -> set[str]:
    """Every URL an <img> can load (src, data-src, srcset), resolved against the page it sits on."""
    raw = [img.attrs.get(k, "") for k in ("src", "data-src", "data-lazy-src")]
    for k in ("srcset", "data-srcset"):
        raw += [part.strip().split(" ")[0] for part in img.attrs.get(k, "").split(",")]
    out = set()
    for r in raw:
        if r.strip():
            try:
                out.add(urllib.parse.urljoin(page_url, r.strip()))
            except ValueError:
                pass
    return out


def same_image(a: str, b: str) -> bool:
    """Same host and path (query ignored: a resize of one file), or the same distinctive file name (>= 8 chars)."""
    try:
        ua, ub = urllib.parse.urlsplit(a), urllib.parse.urlsplit(b)
    except ValueError:
        return False
    if (ua.hostname or "").lower() == (ub.hostname or "").lower() and ua.path == ub.path and ua.path not in ("", "/"):
        return True
    fa, fb = ua.path.rsplit("/", 1)[-1], ub.path.rsplit("/", 1)[-1]
    return len(fa) >= 8 and fa == fb


LABEL_WORDS = {"photo", "headshot", "image", "logo", "avatar", "speaker", "profile", "picture", "portrait", "banner",
               "icon", "team", "member", "host", "guest", "author", "the", "of", "and"}


def labels_other_person(label: str, person: str, others: set[str]) -> bool:
    """An alt/title that names someone else: another candidate, or a personal-name shape (2-4 capitalised words that
    are not generic labels like 'Speaker Photo') without this person's full name."""
    if not label.strip() or names_person(label, person):
        return False
    if any(names_person(label, o) for o in others):
        return True
    words = label.strip().split()
    return 2 <= len(words) <= 4 and all(re.fullmatch(r"[A-Z][\w.'\-]*", w) for w in words) \
        and not {w.lower().strip(".") for w in words} & LABEL_WORDS


def page_carries(html: str, person: str, image_url: str, page_url: str = "", others: set[str] = frozenset()) -> str | None:
    """None if the page binds this image to the person; else the reason.

    Binding, not co-occurrence: on a lineup page every speaker's name and photo share one HTML file. The image must be
    a real <img> element on the page (src resolved against page_url) and either its alt/title IS the person's full name,
    or its own card (the smallest element around the <img> whose text has the full name) names no other candidate and
    holds no other photo (SVG/data: icons aside). An alt/title that names someone else rejects the image outright."""
    others = {o for o in others if norm_name(o) != norm_name(person)}
    _, imgs = parse_html(html)
    alts = " | ".join(i.attrs.get(k, "") for i in imgs for k in ("alt", "title"))
    if not names_person(visible(html) + " | " + alts, person):
        return f"source page does not print the full name {person!r}"
    hits = [i for i in imgs if any(same_image(u, image_url) for u in img_urls(i, page_url or image_url))]
    if not hits:
        return "image not found on the source page (the photo must sit on a page that names the person)"
    for i in hits:
        for k in ("alt", "title"):
            if labels_other_person(i.attrs.get(k, ""), person, others):
                return f"the image's {k} text names someone else ({i.attrs[k][:60]!r})"
    for i in hits:
        if any(norm_name(i.attrs.get(k, "")) == norm_name(person) for k in ("alt", "title")):
            return None
        n = i.parent
        while n is not None:
            t = n.text()
            longer = [o for o in others if names_person(o, person)]    # 'Pat Lee Jr.' must not count as 'Pat Lee'
            masked = t
            for o in longer:
                masked = re.sub(r"(?<!\w)" + r"\W+".join(map(re.escape, o.split())) + r"(?!\w)", " ", masked,
                                flags=re.I)
            if names_person(masked, person):
                own = re.sub(r"(?<!\w)" + r"\W+".join(map(re.escape, person.split())) + r"(?!\w)", " ", t, flags=re.I)
                if any(names_person(own, o) for o in others):
                    break      # the smallest card with this name also names another candidate: not its own card
                if any(not any(same_image(u, image_url) for u in img_urls(x, page_url or image_url))
                       and not all(u.lower().split("?")[0].endswith(".svg") or u.startswith("data:")
                                   for u in img_urls(x, page_url or image_url))
                       for x in descendants(n, "img")):
                    break      # the card holds another photo too: a lineup row or a page, not this person's card
                return None
            n = n.parent
    return "image is on the page but not bound to this person's name (on a lineup page that may be someone else)"


def http_get(url: str, limit: int) -> tuple[int, str, bytes, str]:
    """(status, content type, first `limit` bytes, final URL after redirects)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 (https only, checked above)
        return r.status, r.headers.get("Content-Type", ""), r.read(limit), r.geturl()


NOT_PHOTO = ("image/svg", "image/x-icon", "image/vnd.microsoft.icon")


def source_problem(person: str, url: str, src: str, others: set[str], get) -> str | None:
    """Fetch source_page (following redirects) and check it binds `url` to `person`. None = bound."""
    try:
        src_ok = urllib.parse.urlsplit(src).scheme in ("http", "https")
    except ValueError:
        src_ok = False
    if not src or not src_ok:
        return "no source_page: a photo needs the page that names the person"
    try:
        _, _, body, final_src = get(src, MAX_HTML)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
        return f"source page fetch failed: {e}"
    return page_carries(body.decode("utf-8", "replace"), person, url, final_src or src, others)


def image_problem(url: str, get) -> str | None:
    """The image loads as a photo, and the URL it redirects to passes the same static check. None = fine."""
    try:
        status, ctype, _, final = get(url, 2048)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
        return f"image fetch failed: {e}"
    p = url_problem(final or url)
    if p:
        return f"image redirects to {(final or url)[:60]}: {p}"
    if status != 200 or not ctype.lower().startswith("image/"):
        return f"image URL answered {status} {ctype or 'no content-type'}, not an image"
    if ctype.lower().startswith(NOT_PHOTO):
        return f"{ctype} is a logo or icon format, not a photo"
    return None


def verify(cands: list[dict], get=http_get) -> dict:
    """Candidates are tried in order, first pass wins per person: put record icons (from_record) first so the Event page
    and the People page show the same face. Later candidates for a person already verified go to `superseded`, not to
    `rejected` (they are not a missing photo)."""
    verified, rejected, superseded, seen_url = {}, [], [], {}
    everyone = {c["person"] for c in cands if isinstance(c, dict) and isinstance(c.get("person"), str)}
    for c in cands:
        c = c if isinstance(c, dict) else {}
        person, url, src = (c.get(k) if c.get(k) is not None else "" for k in ("person", "image_url", "source_page"))

        def no(why):
            rejected.append({"person": person if isinstance(person, str) else repr(person),
                             "image_url": url if isinstance(url, str) else repr(url), "why": why})
        bad = [k for k, v in (("person", person), ("image_url", url), ("source_page", src)) if not isinstance(v, str)]
        if not c or bad:
            no(f"malformed candidate: {', '.join(bad) or 'entry'} must be a string" if c else
               "malformed candidate: not an object")
            continue
        if not person or not url:
            no("missing person or image_url")
            continue
        if person in verified:
            superseded.append({"person": person, "image_url": url})
            continue
        if url in seen_url and seen_url[url] != person:
            no(f"same image already verified for {seen_url[url]} (a banner or a swapped face)")
            continue
        p = url_problem(url)
        if p:
            no(p)
            continue
        p = None if c.get("from_record") else source_problem(person, url, src, everyone - {person}, get)
        p = p or image_problem(url, get)
        if p:
            no(p)
            continue
        verified[person] = {"image_url": url, "source_page": src, "from_record": bool(c.get("from_record"))}
        seen_url[url] = person
    return {"verified": verified, "rejected": rejected, "superseded": superseded}


SECTION = re.compile(r"^#{2,3}\s+People at-a-glance\s*$", re.I)


BOLD_NAME = re.compile(r"^\s*(?:[-*]\s+)?(?:#{2,5}\s+)?\*\*(.+?)\*\*")
HEAD_NAME = re.compile(r"^\s*(?:[-*]\s+)?#{2,5}\s+(.+?)\s*#*\s*$")


def line_name(line: str) -> str | None:
    """The complete name a People line is about: the bold `**Name**`, else a heading's text before ' — ' or ' ('."""
    m = BOLD_NAME.match(line)
    if m:
        return m.group(1).strip()
    m = HEAD_NAME.match(line)
    if m:
        return re.split(r"\s+—\s+|\s+\(", m.group(1), maxsplit=1)[0].strip()
    return None


def insert(scan_head: str, verified: dict) -> tuple[str, list[str], list[str]]:
    """Put `![Name](url)` under each person's line inside People at-a-glance only.
    Returns (text, names not placed, names ambiguous).

    A person's line is `#### Name …`, `**Name**` or `- **Name**`; the name on the line must EQUAL the person
    (so 'Pat Lee Jr.' is never 'Pat Lee'). Two lines for one person = ambiguous: nothing is inserted for them.
    If an image for that person already sits right under the line, it is replaced (a changed photo never stacks),
    else inserted. Idempotent."""
    lines = scan_head.split("\n")
    start = next((i for i, ln in enumerate(lines) if SECTION.match(ln.strip())), None)
    if start is None:
        return scan_head, list(verified), []
    level = len(lines[start].strip()) - len(lines[start].strip().lstrip("#"))
    end = next((i for i in range(start + 1, len(lines))
                if re.match(r"^#{1,%d}\s" % level, lines[i].strip())), len(lines))
    missing, ambiguous = [], []
    for person, v in verified.items():
        img = f"![{person}]({v['image_url']})"
        idxs = [i for i in range(start + 1, end) if norm_name(line_name(lines[i]) or "") == norm_name(person)]
        if len(idxs) > 1:
            ambiguous.append(person)
            continue
        if not idxs:
            missing.append(person)
            continue
        idx = idxs[0]
        j = idx + 1
        while j < end and lines[j].strip() == "":
            j += 1
        if j < end and re.match(r"^!\[" + re.escape(person) + r"\]\(", lines[j].strip(), re.I):
            lines[j] = img
        else:
            lines[idx + 1:idx + 1] = ["", img, ""]
            end += 3
    return "\n".join(lines), missing, ambiguous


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

    ok("url: Google signed (V4) refused", url_problem(
        "https://storage.googleapis.com/b/p.jpg?X-Goog-Algorithm=GOOG4-RSA-SHA256&X-Goog-Credential=c"
        "&X-Goog-Expires=900&X-Goog-Signature=ab"))
    ok("url: Google signature key alone refused, any case", url_problem("https://storage.googleapis.com/b/p.jpg?x-goog-signature=ab"))
    ok("url: Google expiry key alone refused", url_problem("https://storage.googleapis.com/b/p.jpg?X-GOOG-EXPIRES=60"))
    ok("url: Azure SAS (sig + se) refused", "Azure" in (url_problem(
        "https://acct.blob.core.windows.net/c/p.jpg?sv=2022-11-02&se=2026-12-31T00%3A00Z&sr=b&sp=r&SIG=abc") or ""))
    ok("url: a plain sig= without an expiry passes", url_problem("https://cdn.example/p.jpg?sig=abc") is None)
    ok("url: 'expires' inside a value is not a key", url_problem("https://cdn.example/p.jpg?note=expires%3D1") is None)
    ok("url: non-string refused, no crash", url_problem(5) == "not a URL")

    pad = "<p>" + "x " * 1200 + "</p>"
    html = ('<div><img src="https://cdn.example/team/pat-lee-2026.jpg"><h3>Pat Lee</h3></div>' + pad +
            '<div><img src="//cdn.example/team/sam-ortiz.jpg" alt="Sam Ortiz"></div>' + pad +
            '<div><img src="https://cdn.example/brand/banner.png"></div>' + pad + '<p>Also speaking: Mo Li</p>'
            '<ul><li>link</li></ul><img src="https://cdn.example/logo.svg" alt="Pat Lee">')
    # Adjacent speaker cards, no padding, no alt: the binding must come from each <img>'s own card.
    lineup = ('<section><div class="card"><img src="/img/sam-ortiz-hs.jpg"><h3>Sam Ortiz</h3><p>Host</p></div>'
              '<div class="card"><img src="/img/pat-lee-hs.jpg"><h3>Pat Lee</h3><p>CTO</p></div></section>')
    mislabeled = '<div class="card"><img src="/img/pat-lee-hs.jpg" alt="Sam Ortiz"><h3>Pat Lee</h3></div>'
    scripted = ('<div><h3>Pat Lee</h3></div><script>var hs = "<img src=\'/img/pat-lee-hs.jpg\'>";</script>'
                '<!-- <img src="/img/pat-lee-hs.jpg"> -->')
    jr = ('<div><div><img src="/img/pat-lee-jr.jpg"><h3>Pat Lee Jr.</h3></div>'
          '<div><img src="/img/pat-lee-hs.jpg"><h3>Pat Lee</h3></div></div>')
    pages = {"https://event.example/speakers": html, "https://event.example/lineup": lineup,
             "https://event.example/mislabeled": mislabeled, "https://event.example/scripted": scripted,
             "https://event.example/jr": jr}
    redirects = {"https://cdn.example/moved/pat.jpg": "https://storage.googleapis.com/b/p.jpg?X-Goog-Expires=60"}

    def fake_get(url, limit):
        if url in pages:
            return 200, "text/html", pages[url].encode(), url
        final = redirects.get(url, url)
        if url.endswith(".svg"):
            return 200, "image/svg+xml", b"<svg/>", final
        if url.endswith(".jpg") or url.endswith(".png"):
            return 200, "image/jpeg", b"\xff\xd8", final
        if url.endswith(".html"):
            return 200, "text/html", b"<html>", final
        raise urllib.error.URLError("unreachable")

    src = "https://event.example/speakers"
    good = {"person": "Pat Lee", "image_url": "https://cdn.example/team/pat-lee-2026.jpg", "source_page": src}
    r = verify([good], fake_get)
    ok("verify: photo in the person's own card passes", "Pat Lee" in r["verified"])
    r = verify([{"person": "Sam Ortiz", "image_url": "https://cdn.example/team/sam-ortiz.jpg", "source_page": src}],
               fake_get)
    ok("verify: alt text binds a protocol-relative photo", "Sam Ortiz" in r["verified"])
    r = verify([dict(good, person="Sam Ortiz")], fake_get)
    ok("verify: lineup page, someone else's photo refused (swapped face)",
       r["rejected"] and "not bound" in r["rejected"][0]["why"])
    r = verify([dict(good, person="Ana Ng")], fake_get)
    ok("verify: name absent from the page refused", r["rejected"] and "full name" in r["rejected"][0]["why"])
    ok("names: short surname does not match markup", not names_person(visible("<ul><li>link</li></ul>"), "Bo Li"))
    ok("names: full name, whole words", names_person("Speakers: Pat Lee, CTO", "pat lee")
       and not names_person("Pat Leewood", "Pat Lee"))
    r = verify([{"person": "Mo Li", "image_url": "https://cdn.example/brand/banner.png", "source_page": src}], fake_get)
    ok("verify: an unbound banner refused (the page is not its card)",
       r["rejected"] and "not bound" in r["rejected"][0]["why"])
    r = verify([dict(good, image_url="https://cdn.example/logo.svg")], fake_get)
    ok("verify: an SVG logo refused even with the name in alt", r["rejected"] and "logo" in r["rejected"][0]["why"])
    r = verify([dict(good, image_url="https://cdn.example/other/someone-else.jpg")], fake_get)
    ok("verify: image absent from the source page refused", r["rejected"] and "not found" in r["rejected"][0]["why"])
    r = verify([dict(good, source_page="")], fake_get)
    ok("verify: no source page refused", r["rejected"] and "source_page" in r["rejected"][0]["why"])

    lu = "https://event.example/lineup"
    sam_c = {"person": "Sam Ortiz", "image_url": "https://event.example/img/sam-ortiz-hs.jpg", "source_page": lu}
    pat_wrong = {"person": "Pat Lee", "image_url": "https://event.example/img/sam-ortiz-hs.jpg", "source_page": lu}
    r = verify([pat_wrong], fake_get)
    ok("verify: adjacent cards, Pat given Sam's image refused (Pat alone in the run)",
       not r["verified"] and "not bound" in r["rejected"][0]["why"])
    r = verify([pat_wrong, sam_c], fake_get)
    ok("verify: adjacent cards, Pat given Sam's image refused; Sam's own image passes",
       list(r["verified"]) == ["Sam Ortiz"] and r["rejected"][0]["person"] == "Pat Lee")
    r = verify([dict(pat_wrong, image_url="https://event.example/img/pat-lee-hs.jpg"), sam_c], fake_get)
    ok("verify: adjacent cards, each correct image passes (relative src resolved)",
       set(r["verified"]) == {"Pat Lee", "Sam Ortiz"} and not r["rejected"])
    r = verify([dict(pat_wrong, image_url="https://other-host.example/assets/pat-lee-hs.jpg")], fake_get)
    ok("verify: same distinctive file name on another host still binds", "Pat Lee" in r["verified"])
    r = verify([dict(pat_wrong, image_url="https://event.example/img/pat-lee-hs.jpg",
                     source_page="https://event.example/mislabeled")], fake_get)
    ok("verify: alt naming another person refused", r["rejected"] and "names someone else" in r["rejected"][0]["why"])
    r = verify([dict(pat_wrong, image_url="https://event.example/img/pat-lee-hs.jpg",
                     source_page="https://event.example/scripted")], fake_get)
    ok("verify: image referenced only in a <script> (or a comment) refused",
       r["rejected"] and "not found" in r["rejected"][0]["why"])
    r = verify([dict(pat_wrong, image_url="https://event.example/img/pat-lee-jr.jpg",
                     source_page="https://event.example/jr"),
                {"person": "Pat Lee Jr.", "image_url": "https://event.example/img/x.jpg", "source_page": lu}],
               fake_get)
    ok("verify: 'Pat Lee Jr.' card does not bind 'Pat Lee'", "Pat Lee" not in r["verified"])
    r = verify([dict(good, image_url="https://cdn.example/moved/pat.jpg", from_record=True)], fake_get)
    ok("verify: image that redirects to a signed, expiring URL refused",
       r["rejected"] and "redirects" in r["rejected"][0]["why"])
    r = verify([{"person": "Pat Lee", "image_url": "https://cdn.example/x/notimage.html", "from_record": True}],
               fake_get)
    ok("verify: URL that is not an image refused", r["rejected"] and "not an image" in r["rejected"][0]["why"])
    rec = {"person": "Pat Lee", "image_url": "https://cdn.example/rec/pl.png", "from_record": True,
           "source_page": None}
    r = verify([rec, good], fake_get)
    ok("verify: record icon first wins (null source_page fine); the new candidate is superseded, not rejected",
       r["verified"]["Pat Lee"]["image_url"].endswith("pl.png") and not r["rejected"] and len(r["superseded"]) == 1)
    r = verify([{"person": "Pat Lee", "image_url": "https://cdn.example/rec/x.png", "from_record": True},
                {"person": "Sam Ortiz", "image_url": "https://cdn.example/rec/x.png", "from_record": True}], fake_get)
    ok("verify: one image for two people refused", len(r["verified"]) == 1 and "same image" in r["rejected"][0]["why"])
    r = verify([dict(good, source_page="https://down.example/")], fake_get)
    ok("verify: unreachable source page refused", r["rejected"] and "fetch failed" in r["rejected"][0]["why"])
    try:
        r = verify([dict(good, source_page=["https://x"]), dict(good, image_url=7), "not-a-dict",
                    dict(good, person={"n": 1}), good], fake_get)
        ok("verify: malformed candidates rejected one by one; the good one still verifies",
           len(r["rejected"]) == 4 and all("malformed" in x["why"] for x in r["rejected"])
           and "Pat Lee" in r["verified"])
    except Exception as e:  # noqa: BLE001 (the test is that nothing raises)
        ok(f"verify: malformed candidates do not crash the run ({type(e).__name__})", False)

    head = ("## Quick Take\n**Pat Lee** is the draw tonight.\n\n## People at-a-glance\n"
            "#### Pat Lee — CTO, Acme (speaker)\n- *Who:* x\n\n- **Sam Ortiz** — host\n- Pronouns: unstated\n\n"
            "## Questions to ask\n**Nobody Here** asked\n")
    v = {"Pat Lee": {"image_url": "https://cdn.example/p.jpg"}, "Sam Ortiz": {"image_url": "https://cdn.example/s.jpg"},
         "Nobody Here": {"image_url": "https://cdn.example/n.jpg"}}
    out, missing, amb = insert(head, v)
    ok("insert: image right under the #### heading",
       "#### Pat Lee — CTO, Acme (speaker)\n\n![Pat Lee](https://cdn.example/p.jpg)\n" in out)
    ok("insert: never in Quick Take", "**Pat Lee** is the draw tonight.\n\n## People" in out)
    ok("insert: a bulleted **Name** line works", "- **Sam Ortiz** — host\n\n![Sam Ortiz](https://cdn.example/s.jpg)" in out)
    ok("insert: a name outside People at-a-glance is not placed", missing == ["Nobody Here"] and not amb)
    out2, _, _ = insert(out, v)
    ok("insert: idempotent", out2 == out)
    out3, _, _ = insert(out, {"Pat Lee": {"image_url": "https://cdn.example/p2.jpg"}})
    ok("insert: a changed photo replaces the old one", "p2.jpg" in out3 and "p.jpg)" not in out3)
    ok("insert: no People at-a-glance section places nothing", insert("## Quick Take\n", v)[1] == list(v))
    jr_head = "## People at-a-glance\n**Pat Lee Jr.** — founder\n\n**Pat Lee** — CTO\n"
    out4, miss4, amb4 = insert(jr_head, {"Pat Lee": {"image_url": "https://cdn.example/p.jpg"}})
    ok("insert: exact name, so Pat Lee's photo skips **Pat Lee Jr.** and lands under **Pat Lee**",
       out4 == "## People at-a-glance\n**Pat Lee Jr.** — founder\n\n**Pat Lee** — CTO\n\n"
               "![Pat Lee](https://cdn.example/p.jpg)\n\n" and not miss4 and not amb4)
    out5, _, _ = insert("## People at-a-glance\n#### Pat Lee Jr. (speaker)\n#### Pat Lee — CTO\n",
                        {"Pat Lee": {"image_url": "https://cdn.example/p.jpg"}})
    ok("insert: exact heading name before ' — ' / ' ('",
       out5.index("![Pat Lee]") > out5.index("#### Pat Lee — CTO"))
    dup = "## People at-a-glance\n#### Pat Lee — CTO, Acme\n- **Pat Lee** — CTO, Beta\n"
    out6, miss6, amb6 = insert(dup, {"Pat Lee": {"image_url": "https://cdn.example/p.jpg"}})
    ok("insert: two lines for one name = ambiguous, nothing inserted", out6 == dup and amb6 == ["Pat Lee"] and not miss6)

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
            text, missing, ambiguous = insert(Path(a.scan_head).read_text(), res.get("verified", {}))
            Path(a.out).write_text(text)
            print(f"headshots: inserted {len(res.get('verified', {})) - len(missing) - len(ambiguous)}; "
                  f"not found in the Scan head: {', '.join(missing) or 'none'}; "
                  f"ambiguous (two lines, nothing inserted): {', '.join(ambiguous) or 'none'}")
    except (OSError, ValueError) as e:
        print(f"headshots: could not run: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
