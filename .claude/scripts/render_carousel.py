#!/usr/bin/env python3
"""Render a carousel HTML file to an upload-ready 4:5 PDF and verify it (YED-259).

The deterministic half of carousel work, so a render can't "look done" and still be wrong:
  1. overflow check — loads the page in headless Chrome with a small probe script and reports, per
     slide, any element that spills past the 1080x1350 frame or any slide whose content overflows;
     footer collision check — any visible text or media that overlaps the text or media of a pinned
     (absolutely positioned) footer or source box such as .foot or .srcline. That overlap stays inside the frame,
     so the overflow check alone missed it (YED-302);
  2. PDF render — headless Chrome --print-to-pdf (method in content-patterns/visual-briefs.md);
  3. verify — page count equals the number of .slide elements and every page is 810x1013 pt;
  4. preview — optional PNG of the stacked slides for a visual check;
  5. --x — also export each slide as a 1:1 PNG for X (E-05): X has no PDF carousels;
  6. publish — a passing render inside `Event Content/<event>/` is copied write-once into Google
     Drive by publish_finals.py (YED-621, ADR-20); ESEP_PUBLISH=off skips it.

Prints a JSON report; exit 0 only if every check passes.

Usage: render_carousel.py <in.html> [--out out.pdf] [--png preview.png] [--x]
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

PROBE = """
<script>
window.addEventListener('load', () => {
  const out = [], hits = [];
  const label = el => el.tagName.toLowerCase() + (el.className && typeof el.className === 'string' ? '.' + el.className.split(' ')[0] : '');
  // Pinned footer/source boxes (YED-302): absolutely positioned and named like a footer. The house
  // carousels use .foot, .srcline, .src-line, .src, .footer, .credit and <footer>.
  const FOOT = /^(foot|footer|footnote|fnote|src|srcline|src-line|source|sources|credit|credits)$/;
  const pinned = el => (el.tagName === 'FOOTER' || Array.from(el.classList).some(c => FOOT.test(c)))
    && ['absolute', 'fixed'].includes(getComputedStyle(el).position);
  const visible = el => { for (; el; el = el.parentElement) { const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') return false; } return true; };
  const overlap = (a, b) => [Math.min(a.right, b.right) - Math.max(a.left, b.left), Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)];
  document.querySelectorAll('.slide').forEach((s, i) => {
    // "Ink": the line boxes of visible text, plus media elements. Both sides of the test are ink, not
    // element boxes: a full-width .foot holding only a right-aligned page number shares its band with
    // a .src-line by design, and a block's empty width overlaps nothing a reader sees. Media covering
    // over half the slide is a background and is left out.
    const ink = [];
    const tw = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
    for (let t; (t = tw.nextNode());) {
      if (!t.textContent.trim() || !visible(t.parentElement)) continue;
      const rg = document.createRange(); rg.selectNodeContents(t);
      Array.from(rg.getClientRects()).forEach(r => ink.push({el: t.parentElement, r, text: t.textContent.trim().slice(0, 60)}));
    }
    s.querySelectorAll('img, svg, canvas, video').forEach(el => {
      const r = el.getBoundingClientRect();
      if (r.width * r.height < 0.5 * s.clientWidth * s.clientHeight && visible(el)) ink.push({el, r, text: el.getAttribute('alt') || ''});
    });
    const feet = Array.from(s.querySelectorAll('*')).filter(pinned);
    const seen = new Map(), ids = new Map();
    const id = el => { if (!ids.has(el)) ids.set(el, ids.size); return ids.get(el); };
    feet.forEach(f => {
      const fink = ink.filter(k => f.contains(k.el)).map(k => k.r);
      ink.forEach(({el, r, text}) => {
        if (f.contains(el) || el.contains(f)) return;
        let w = 0, h = 0;
        fink.forEach(fr => { const [ow, oh] = overlap(r, fr); if (ow > 2 && oh > h) { w = ow; h = oh; } });
        if (w <= 2 || h <= 2) return;
        // one finding per (element, footer), carrying its deepest line; two pinned boxes overlapping
        // each other count once
        const other = feet.find(g => g.contains(el));
        const key = other ? [id(other), id(f)].sort().join('~') : id(el) + '>' + id(f);
        const prev = seen.get(key);
        if (prev && prev.overlap_px[1] >= Math.round(h)) return;
        if (prev) { prev.overlap_px = [Math.round(w), Math.round(h)]; prev.text = text; return; }
        const hit = {slide: i + 1, issue: 'content collides with pinned footer', el: label(el), footer: label(f), overlap_px: [Math.round(w), Math.round(h)], text};
        seen.set(key, hit); hits.push(hit);
      });
    });
    const r = s.getBoundingClientRect();
    if (s.scrollHeight > s.clientHeight + 1 || s.scrollWidth > s.clientWidth + 1)
      out.push({slide: i + 1, issue: 'content overflows slide', over_px: Math.max(s.scrollHeight - s.clientHeight, s.scrollWidth - s.clientWidth)});
    s.querySelectorAll('*').forEach(el => {
      const e = el.getBoundingClientRect();
      if (e.width === 0 || e.height === 0) return;
      const over = Math.max(e.right - r.right, e.bottom - r.bottom, r.left - e.left, r.top - e.top);
      if (over > 2) out.push({slide: i + 1, issue: 'element outside frame', el: el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).split(' ')[0] : ''), over_px: Math.round(over), text: (el.textContent || '').trim().slice(0, 60)});
    });
  });
  const m = document.createElement('meta'); m.name = 'render-probe';
  m.content = JSON.stringify({slides: document.querySelectorAll('.slide').length, problems: out.slice(0, 40), collisions: hits.slice(0, 40)});
  document.head.appendChild(m);
});
</script>
"""


def file_url(path: str) -> str:
    """Percent-encoded file:// URL. Plain "file://" + path breaks on "?" or "#" in a folder
    name (e.g. an event titled "Can your agents actually ship?"): Chrome reads them as a
    query/fragment, the probe never runs and a letter-size PDF comes back (YED-301)."""
    return pathlib.Path(path).resolve().as_uri()


def chrome():
    for p in ("/Applications/Tech Stack/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
        if os.path.exists(p):
            return p
    try:
        app = subprocess.run(["mdfind", "kMDItemCFBundleIdentifier == 'com.google.Chrome'"],
                             capture_output=True, text=True, timeout=10).stdout.split("\n")[0].strip()
        if app:
            return os.path.join(app, "Contents/MacOS/Google Chrome")
    except (OSError, subprocess.SubprocessError):
        pass
    # Linux fallbacks (E-09 YED-258 PR B): sandbox/CI containers ship chromium, not
    # macOS Chrome. macOS probe stays first, so Alex's Mac behavior is unchanged.
    for p in ("/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"):
        if os.path.exists(p):
            return p
    return None


def run(bin_, args, timeout=90):
    return subprocess.run([bin_, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                           "--virtual-time-budget=3000", *args], capture_output=True, text=True, timeout=timeout)


# ---- pure checks (E-07 item 5): everything verifiable without Chrome ----
def pdf_page_count(pdf: bytes) -> int:
    """/Type /Page objects, excluding /Pages."""
    return len(re.findall(rb"/Type\s*/Page[^s]", pdf))


def pdf_page_sizes_pt(pdf: bytes) -> list:
    """Deduplicated MediaBox sizes, formatted like '810x1013'."""
    boxes = re.findall(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", pdf)
    return sorted({f"{float(w):.0f}x{float(h):.0f}" for w, h in boxes})


def parse_probe(dom: str) -> dict:
    m = re.search(r'<meta name="render-probe" content="([^"]*)"', dom)
    return json.loads(m.group(1).replace("&quot;", '"').replace("&amp;", "&")) if m \
        else {"slides": None, "problems": ["probe did not run"]}


def pdf_verify(probe: dict, pdf: bytes) -> dict:
    """The four render checks: no overflow findings, no content colliding with a pinned footer,
    page count matches the .slide count, every page is the 4:5 810x1013pt box."""
    pages = pdf_page_count(pdf)
    sizes = pdf_page_sizes_pt(pdf)
    return {"pdf_pages": pages, "page_sizes_pt": sizes,
            "checks": {"no_overflow": not probe["problems"],
                       "no_footer_collision": not probe.get("collisions"),
                       "page_count_matches_slides": probe["slides"] is not None and pages == probe["slides"],
                       "pages_are_4x5": sizes == ["810x1013"]}}


# ---- X export (E-05): X has no PDF carousels, so each slide exports as a 1:1 PNG ----
X_SQUARE_PX = 1080


def x_export_geometry(slide_w: int, slide_h: int, out: int = X_SQUARE_PX) -> dict:
    """Pure 1:1 sizing maths for --x. The slide (rendered 1080x1350, 4:5) fits inside a
    square canvas with letterbox — never cropped. Returns the Chrome viewport, the uniform
    scale, the on-canvas rendered size, and the letterbox offset."""
    scale = min(out / slide_w, out / slide_h)
    w, h = round(slide_w * scale), round(slide_h * scale)
    return {"viewport": [out, out], "scale": scale, "rendered": [w, h],
            "offset": [round((out - w) / 2), round((out - h) / 2)]}


def x_export_js(index: int, geom: dict) -> str:
    """The per-slide export script: hide every other .slide, scale and letterbox the target
    one per the geometry. Injected before </body>; runs on load."""
    return """
<script>
window.addEventListener('load', () => {
  const slides = Array.from(document.querySelectorAll('.slide'));
  const s = slides[%d];
  if (!s) return;
  document.body.style.margin = '0';
  document.body.style.overflow = 'hidden';
  document.body.style.background = '#000';
  slides.forEach(el => { if (el !== s) el.style.display = 'none'; });
  s.style.position = 'fixed';
  s.style.left = '%dpx';
  s.style.top = '%dpx';
  s.style.transformOrigin = 'top left';
  s.style.transform = 'scale(%s)';
});
</script>
""" % (index, geom["offset"][0], geom["offset"][1], geom["scale"])


def selftest():
    """--selftest: the pure checks only — page count, 4:5 aspect maths, the overflow-findings
    gate, and probe-meta parsing — on inline synthetic fixtures. No Chrome, no network, no writes."""
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    pages3 = (b"/Type /Catalog\n"
              b"/Type /Pages\n"
              b"/Type /Page /MediaBox [0 0 810 1013]\n"
              b"/Type /Page /MediaBox [0 0 810 1013.0]\n"
              b"/Type /Page /MediaBox [0 0 810.0 1013]\n")
    ok_probe = {"slides": 3, "problems": []}
    ck("page count: counts /Page objects, not /Pages",
       pdf_page_count(pages3) == 3 and pdf_page_count(b"/Type /Pages") == 0)
    ck("4:5 maths: dedupes float-formatted MediaBoxes to the one expected size",
       pdf_page_sizes_pt(pages3) == ["810x1013"])
    ck("verify: three pages, three slides, no findings -> all checks pass",
       pdf_verify(ok_probe, pages3)["checks"] == {"no_overflow": True,
                                                  "no_footer_collision": True,
                                                  "page_count_matches_slides": True,
                                                  "pages_are_4x5": True})

    wrong_size = b"/Type /Page /MediaBox [0 0 810 1012]\n"
    ck("4:5 maths: a non-4:5 page size fails pages_are_4x5",
       pdf_verify(ok_probe, wrong_size)["checks"]["pages_are_4x5"] is False
       and pdf_page_sizes_pt(wrong_size) == ["810x1012"])
    short_pdf = b"/Type /Page /MediaBox [0 0 810 1013]\n"
    ck("page count: fewer pages than slides fails the count check",
       pdf_verify({"slides": 2, "problems": []}, short_pdf)["checks"]["page_count_matches_slides"] is False)
    ck("page count: a probe that never ran (slides None) fails the count check",
       pdf_verify({"slides": None, "problems": []}, short_pdf)["checks"]["page_count_matches_slides"] is False)
    ck("overflow: any probe finding trips no_overflow",
       pdf_verify({"slides": 1, "problems": [{"slide": 1, "issue": "content overflows slide", "over_px": 12}]},
                  short_pdf)["checks"]["no_overflow"] is False)
    collided = pdf_verify({"slides": 1, "problems": [], "collisions": [
        {"slide": 1, "issue": "content collides with pinned footer", "el": "div.matrix-note",
         "footer": "div.srcline", "overlap_px": [846, 30]}]}, short_pdf)["checks"]
    ck("footer collision (YED-302): a collision fails its own check even with no overflow",
       collided["no_footer_collision"] is False and collided["no_overflow"] is True)

    dom = '<html><head><meta name="render-probe" content="{&quot;slides&quot;: 3, ' \
          '&quot;problems&quot;: [{&quot;slide&quot;: 2, &quot;issue&quot;: &quot;element outside frame&quot;, &quot;over_px&quot;: 5}]}"></head></html>'
    parsed = parse_probe(dom)
    ck("probe parse: HTML-escaped probe meta round-trips to the probe dict",
       parsed["slides"] == 3 and parsed["problems"][0]["over_px"] == 5)
    ck("probe parse: a missing probe degrades to slides None + a finding",
       parse_probe("<html></html>") == {"slides": None, "problems": ["probe did not run"]})

    # X export maths (E-05): a 4:5 slide letterboxed into a 1:1 PNG, never cropped
    geom = x_export_geometry(1080, 1350)
    ck("x export: a 1080x1350 slide scales to 864x1080 centered on a 1080x1080 canvas",
       geom == {"viewport": [1080, 1080], "scale": 0.8, "rendered": [864, 1080], "offset": [108, 0]})
    ck("x export: the rendered area fits the canvas with the slide's aspect preserved",
       geom["rendered"][0] <= X_SQUARE_PX and geom["rendered"][1] <= X_SQUARE_PX
       and geom["rendered"][0] / geom["rendered"][1] == 1080 / 1350)
    sq = x_export_geometry(1350, 1350)
    ck("x export: an already-square slide gets zero letterbox offset",
       sq["rendered"] == [1080, 1080] and sq["offset"] == [0, 0] and sq["scale"] == 0.8)
    js = x_export_js(2, geom)
    ck("x export: the per-slide script targets slide 3, scales and letterboxes it",
       "slides[2]" in js and "scale(0.8)" in js and "left = '108px'" in js and "top = '0px'" in js)

    # file URLs (YED-301): "?" and "#" in a folder name must be percent-encoded
    u = file_url("/tmp/11 02 26 Can your agents actually ship?/a#b/carousel.html")
    ck("file url: '?', '#' and spaces in the path are percent-encoded",
       u.startswith("file:///") and "?" not in u and "#" not in u and " " not in u
       and "ship%3F" in u and "a%23b" in u)

    fails = [n for n, ok in checks if not ok]
    for n, ok in checks:
        print(f"  {'✓' if ok else '✗'} {n}")
    print(f"selftest: {len(checks) - len(fails)}/{len(checks)} render-carousel cases pass")
    return 0 if not fails else 1


def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser()
    ap.add_argument("html")
    ap.add_argument("--out")
    ap.add_argument("--png")
    ap.add_argument("--x", action="store_true",
                    help="also export each slide as a 1:1 PNG for X (E-05)")
    a = ap.parse_args()
    src = os.path.abspath(a.html)
    out = os.path.abspath(a.out or re.sub(r"\.html?$", "", src) + ".pdf")
    report = {"html": src, "pdf": out, "ok": False}
    bin_ = chrome()
    if not bin_:
        report["error"] = "Chrome not found; fall back to the Artifact + Cmd-P path in visual-briefs.md"
        print(json.dumps(report, indent=1))
        return 1

    # 1. overflow probe on a temp copy in the same folder (keeps relative image paths working)
    html = open(src, encoding="utf-8").read()
    probed = html.replace("</body>", PROBE + "</body>") if "</body>" in html else html + PROBE
    fd, tmp = tempfile.mkstemp(suffix=".html", dir=os.path.dirname(src), prefix=".probe-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(probed)
    try:
        dom = run(bin_, ["--window-size=1080,1350", "--dump-dom", file_url(tmp)]).stdout
    finally:
        os.remove(tmp)
    probe = parse_probe(dom)
    report["slides"] = probe["slides"]
    report["overflow"] = probe["problems"]
    report["footer_collision"] = probe.get("collisions", [])

    # 2. render the original file
    r = run(bin_, ["--print-to-pdf=" + out, file_url(src)])
    if not os.path.exists(out):
        report["error"] = "PDF not written: " + (r.stderr or "")[-300:]
        print(json.dumps(report, indent=1))
        return 1

    # 3. verify pages and size (pure checks)
    pdf = open(out, "rb").read()
    report.update(pdf_verify(probe, pdf))

    # 4. optional stacked preview
    if a.png and probe["slides"]:
        h = probe["slides"] * 1350
        run(bin_, ["--screenshot=" + os.path.abspath(a.png), f"--window-size=1080,{h}", file_url(src)])
        report["preview_png"] = os.path.abspath(a.png)

    # 5. X export (E-05): one 1:1 PNG per slide — X has no PDF carousels
    if a.x and probe["slides"]:
        geom = x_export_geometry(1080, 1350)
        base = re.sub(r"\.pdf$", "", out)
        pngs = []
        for i in range(probe["slides"]):
            target = f"{base}-x-{i + 1:02d}.png"
            html_i = html.replace("</body>", x_export_js(i, geom) + "</body>") if "</body>" in html \
                else html + x_export_js(i, geom)
            fd, tmp_i = tempfile.mkstemp(suffix=".html", dir=os.path.dirname(src), prefix=f".x-export-{i + 1:02d}-")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(html_i)
            try:
                run(bin_, [f"--screenshot={target}", "--hide-scrollbars",
                           f"--window-size={geom['viewport'][0]},{geom['viewport'][1]}", file_url(tmp_i)])
            finally:
                os.remove(tmp_i)
            if not os.path.exists(target):
                report.setdefault("x_export_errors", []).append(f"PNG not written: {target}")
                continue
            pngs.append(target)
        report["x_pngs"] = pngs

    report["ok"] = all(report["checks"].values())

    # 6. publish (YED-621, ADR-20): a passing render inside Event Content/<event>/ is copied one way
    # into Drive, write-once, so the final reaches the laptop and phone whichever machine rendered it.
    # A failed publish fails the render: a final stuck on one machine is the failure this prevents.
    # ESEP_PUBLISH=off opts out explicitly (tests, scratch renders).
    if report["ok"] and os.environ.get("ESEP_PUBLISH", "").lower() != "off":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import publish_finals
        if publish_finals.event_name_for(src):
            files = [src, out] + ([report["preview_png"]] if report.get("preview_png") else []) \
                + report.get("x_pngs", [])
            try:
                report["publish"] = publish_finals.publish(files)
            except (publish_finals.PublishError, OSError) as e:
                report["publish"] = {"ok": False, "error": str(e),
                                     "fix": "set ESEP_FINALS_ROOT, or rerun publish_finals.py on these files"}
                report["ok"] = False

    print(json.dumps(report, indent=1))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
