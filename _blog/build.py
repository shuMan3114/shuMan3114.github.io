#!/usr/bin/env python3
"""Builds the blog from the sources in _blog/.

    python3 _blog/build.py

Reads _blog/posts.txt (the list of topics and posts, published and planned),
converts every published post (.tex or .md) to HTML with pandoc, resolves
\\ref / \\eqref / \\postref across ALL posts, and writes:

    blog/index.html                     the blog home page
    blog/<topic>/index.html             one page per topic
    blog/<topic>/<post>/index.html      one page per post (+ its images)

Needs pandoc (brew install pandoc). Only the Python standard library otherwise.
Folders starting with "_" are not published by GitHub Pages, so _blog/ (your
sources) stays out of the site; only the generated blog/ folder is served.
"""
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent          # _blog/
ROOT = HERE.parent                              # the website folder
OUT = ROOT / "blog"
MANIFEST = HERE / "posts.txt"
SITE_TITLE = "Himanshu"

warnings = []
written = set()          # every file this build writes, so stale ones can be removed

def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    written.add(str(path.relative_to(ROOT)))
def warn(msg):
    if msg in warnings:
        return
    warnings.append(msg)
    print("  ! " + msg)


# ----------------------------------------------------------------- manifest

def slugify(s):
    s = re.sub(r"[’'`]", "", s.lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "post"

def read_manifest():
    """posts.txt:
        # comment
        ## Topic name
        Title of a published post | 2026-12-20 | interp/my-post.tex
    Each topic points to the section about it in the intro post, found by the
    label plan:<topic-folder> (e.g. \\label{plan:interp}); "## Name -> other:label" picks another.
    Lines without a date and file are ignored (they never appear on the site).
    Posts above the first topic are shown at the top of the blog ("Start here").
    """
    if not MANIFEST.exists():
        sys.exit(f"Missing {MANIFEST}")
    topics, current = [], {"name": None, "slug": None, "posts": []}
    topics.append(current)
    for n, raw in enumerate(MANIFEST.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or (line.startswith("#") and not line.startswith("## ")):
            continue
        if line.startswith("## "):
            name, _, plan = line[3:].partition("->")
            name = name.strip()
            current = {"name": name, "slug": slugify(name), "posts": [], "plan": plan.strip() or "plan:" + slugify(name)}
            topics.append(current)
            continue
        parts = [p.strip() for p in line.split(" | ")]
        if len(parts) < 3:
            continue          # not published: kept out of the site entirely
        post = {"title": parts[0], "topic": current, "line": n, "published": False}
        if len(parts) >= 3 and parts[2]:
            src = HERE / parts[2]
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[1]):
                warn(f"posts.txt line {n}: date should look like 2026-12-20, got '{parts[1]}'")
            if not src.exists():
                warn(f"posts.txt line {n}: {parts[2]} not found, listing it as planned")
            else:
                post.update(published=True, date=parts[1], src=src,
                            slug=parts[3] if len(parts) > 3 and parts[3] else slugify(src.stem))
        current["posts"].append(post)
    return topics


# ----------------------------------------------------------------- paths

def post_dir(p):
    t = p["topic"]["slug"]
    return OUT / t / p["slug"] if t else OUT / p["slug"]

def rel(from_dir, to_file):
    """Relative link from a page in from_dir to a file (works on GitHub Pages and when opened locally)."""
    import os
    return os.path.relpath(to_file, from_dir).replace(os.sep, "/")


# ----------------------------------------------------------------- pandoc

def pandoc(src, to_template=None):
    fmt = "latex" if src.suffix == ".tex" else "markdown"
    text = src.read_text(encoding="utf-8")
    if fmt == "markdown":
        # let markdown posts use the same \ref{...} / \eqref{...} / \postref{...} as LaTeX
        text = re.sub(r"\\(eq)?ref\{([^}]+)\}",
                      lambda m: f'<a href="#{m[2]}" data-reference-type="{"eqref" if m[1] else "ref"}" data-reference="{m[2]}">[{m[2]}]</a>', text)
    # \postref{slug} links a whole post; \postref[text]{slug} sets the link text
    text = re.sub(r"\\postref(?:\[([^\]]*)\])?\{([^}]+)\}",
                  lambda m: (f'\\href{{postref:{m[2]}}}{{{m[1] or "postref:" + m[2]}}}' if fmt == "latex"
                             else f'<a href="postref:{m[2]}">{m[1] or "postref:" + m[2]}</a>'), text)
    cmd = ["pandoc", "-f", fmt, "-t", "html5", "--katex", "--number-sections",
           "--no-highlight", "--wrap=none", "--metadata=pagetitle:post"]
    bibs = [b for b in src.parent.glob("*.bib")]
    if bibs or re.search(r"\\(bibliography|addbibresource)\{|^bibliography:", text, re.M):
        cmd += ["--citeproc"] + [f"--bibliography={b.name}" for b in bibs]
    with tempfile.NamedTemporaryFile("w", suffix=src.suffix, dir=src.parent, delete=False, encoding="utf-8") as tmp:
        tmp.write(text)
    try:
        def run(extra):
            r = subprocess.run(cmd + extra + [tmp.name], cwd=src.parent, capture_output=True, text=True)
            for l in r.stderr.splitlines():
                if l.strip() and "Could not convert TeX math" not in l:
                    warn(f"{src.name}: {l.strip()}")
            if r.returncode:
                sys.exit(f"pandoc failed on {src}:\n{r.stderr}")
            return r.stdout
        # the page title is the <h1>, so the post's own sections start at <h2>
        body = re.sub(r"<(/?)h([1-5])\b", lambda m: f"<{m[1]}h{int(m[2]) + 1}", run([]))
        with tempfile.NamedTemporaryFile("w", suffix=".tpl", delete=False) as tpl:
            tpl.write("$if(abstract)$$abstract$$endif$")
        try:
            abstract = run(["--template", tpl.name]).strip()
        finally:
            Path(tpl.name).unlink()
    finally:
        Path(tmp.name).unlink()
    return body, abstract


# ----------------------------------------------------------------- labels

DISPLAY = re.compile(r'<span class="math display">(.*?)</span>', re.S)
HEAD = re.compile(r'<h([2-6])([^>]*)>(.*?)</h\1>', re.S)
FIG = re.compile(r'<figure([^>]*)>(.*?)</figure>', re.S)

def number_things(p):
    """Numbers equations and figures, records every label in the post."""
    body, labels = p["body"], {}
    # sections: pandoc already numbered them
    for m in HEAD.finditer(body):
        attrs = m[2]
        i, n = re.search(r'id="([^"]+)"', attrs), re.search(r'data-number="([^"]+)"', attrs)
        if i and n:
            title = re.sub(r"<[^>]+>", "", m[3])
            title = html.unescape(re.sub(r"^\s*" + re.escape(n[1]), "", title)).strip()
            labels[i[1]] = {"kind": "section", "num": n[1], "title": title}
    # equations: \label{x} inside display maths becomes \tag{n}
    eq = [0]
    def do_eq(m):
        tex = m[1]
        found = re.findall(r"\\label\{([^}]+)\}", tex)
        if not found:
            return m[0]
        nums = []
        for lab in found:
            eq[0] += 1
            nums.append(str(eq[0]))
            labels[lab] = {"kind": "equation", "num": str(eq[0])}
        tex = re.sub(r"\\label\{[^}]+\}", "", tex).rstrip()
        anchors = "".join(f'<span id="{html.escape(l)}" class="anchor"></span>' for l in found[1:])
        return f'{anchors}<span class="math display" id="{html.escape(found[0])}">{tex} \\tag{{{",".join(nums)}}}</span>'
    body = DISPLAY.sub(do_eq, body)
    # figures
    fig = [0]
    def do_fig(m):
        fig[0] += 1
        i = re.search(r'id="([^"]+)"', m[1])
        if i:
            labels[i[1]] = {"kind": "figure", "num": str(fig[0])}
        inner = re.sub(r"<figcaption[^>]*>", f"<figcaption><strong>Figure {fig[0]}.</strong> ", m[2], count=1)
        return f"<figure{m[1]}>{inner}</figure>"
    body = FIG.sub(do_fig, body)
    p["body"], p["labels"] = body, labels


# ----------------------------------------------------------------- pages

def page(title, depth_dir, main, desc="", extra_head=""):
    css = rel(depth_dir, ROOT / "assets" / "site.css")
    home = rel(depth_dir, ROOT / "index.html")
    blog = rel(depth_dir, OUT / "index.html")
    logo = '<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><rect width="10" height="10" fill="#000"/><rect x="14" y="14" width="10" height="10" fill="#000"/></svg>'
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light only">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(desc)}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Ibarra+Real+Nova:ital,wght@0,400;0,600;0,700;1,400&family=Public+Sans:ital,wght@0,400;0,700;1,400&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{css}">
{extra_head}</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<div class="scrim"></div>
<header class="site-head">
  <div class="wrap">
    <a class="logo" href="{home}">{logo}<span>{SITE_TITLE}</span></a>
    <button class="burger" aria-label="Open menu" aria-expanded="false" aria-controls="nav">
      <svg width="24" height="18" viewBox="0 0 24 18" aria-hidden="true"><g fill="#000"><rect width="24" height="2"/><rect y="8" width="24" height="2"/><rect y="16" width="24" height="2"/></g></svg>
    </button>
    <nav class="nav" id="nav" aria-label="Main">
      <a href="{home}#/about">About</a>
      <a href="{home}#/interests">Interests</a>
      <a href="{home}#/research">Research</a>
      <a href="{home}#/corporate">Corporate</a>
      <a href="{home}#/collaborations">Collaborations</a>
      <a href="{blog}" class="current">Blog</a>
    </nav>
  </div>
</header>
<main id="main">
{main}
</main>
<footer class="site-foot">
  <div class="wrap">
    <a class="logo" href="{home}">{logo.replace(' fill="#000"', '')}<span>{SITE_TITLE}</span></a>
    <small>Urbana-Champaign, Illinois</small>
    <div class="socials">
      <a href="https://github.com/shuMan3114" aria-label="GitHub"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 .5C5.7.5.7 5.6.7 11.9c0 5 3.3 9.3 7.8 10.8.6.1.8-.2.8-.6v-2c-3.2.7-3.9-1.5-3.9-1.5-.5-1.3-1.3-1.7-1.3-1.7-1-.7.1-.7.1-.7 1.1.1 1.7 1.2 1.7 1.2 1 1.8 2.7 1.3 3.4 1 .1-.7.4-1.3.7-1.6-2.6-.3-5.3-1.3-5.3-5.8 0-1.3.5-2.3 1.2-3.1-.1-.3-.5-1.5.1-3.1 0 0 1-.3 3.2 1.2a11 11 0 0 1 5.8 0c2.2-1.5 3.2-1.2 3.2-1.2.6 1.6.2 2.8.1 3.1.8.8 1.2 1.8 1.2 3.1 0 4.5-2.7 5.5-5.3 5.8.4.4.8 1.1.8 2.2v3.3c0 .4.2.7.8.6a11.4 11.4 0 0 0 7.8-10.8C23.3 5.6 18.3.5 12 .5z"/></svg></a>
      <a href="https://scholar.google.com/citations?user=BhUfEs8AAAAJ&amp;hl=en" aria-label="Google Scholar"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2 1 8l11 6 9-4.9V16h2V8L12 2zM5 13.2V17c0 2.2 3.1 4 7 4s7-1.8 7-4v-3.8l-7 3.8-7-3.8z"/></svg></a>
      <a href="mailto:himanshu.udupi@gmail.com" aria-label="Email"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 5h20v14H2V5zm10 8L3.2 7H20.8L12 13z"/></svg></a>
    </div>
  </div>
</footer>
<script>
const head = document.querySelector(".site-head");
addEventListener("scroll", () => head.classList.toggle("stuck", window.scrollY > 24));
const burger = document.querySelector(".burger"), scrim = document.querySelector(".scrim");
function closeNav(){{ document.body.classList.remove("nav-open"); burger.setAttribute("aria-expanded","false"); }}
burger.addEventListener("click", () => {{ const o = document.body.classList.toggle("nav-open"); burger.setAttribute("aria-expanded", String(o)); }});
scrim.addEventListener("click", closeNav);
addEventListener("keydown", e => {{ if (e.key === "Escape") closeNav(); }});
</script>
</body>
</html>
"""

KATEX = """<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css">
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"
  onload="document.querySelectorAll('.article .math').forEach(el => katex.render(el.textContent, el, {displayMode: el.classList.contains('display'), throwOnError: false}))"></script>
"""

def nice_date(d):
    import datetime
    try:
        return datetime.date.fromisoformat(d).strftime("%-d %b %Y")
    except Exception:
        return d

def post_list(posts, from_dir, empty="Nothing published here yet."):
    out = []
    for p in posts:
        if not p["published"]:
            continue
        href = rel(from_dir, post_dir(p) / "index.html")
        dek = f'<p>{p["dek_text"]}</p>' if p.get("dek_text") else ""
        out.append(f'<a class="post-link" href="{href}"><div class="when">{nice_date(p["date"])}</div><div><h3>{html.escape(p["title"])}</h3>{dek}</div></a>')
    if not out:
        return f'<p class="none">{empty}</p>' if empty else ""
    return '<div class="posts">' + "".join(out) + "</div>"

def plan_pointer(t, from_dir, registry, intro):
    """'What's planned' link from a topic to its section in the intro post."""
    r = registry.get(t["plan"])
    if r:
        q = r["post"]
        href = rel(from_dir, post_dir(q) / "index.html") + "#" + t["plan"]
        return f'<p class="plan">What\'s planned for this topic: <a href="{href}">§{r["num"]} of “{html.escape(q["title"])}”</a></p>'
    if intro:
        warn(f'topic "{t["name"]}": no section labelled {t["plan"]} yet; linking to the top of the intro post')
        return f'<p class="plan">What\'s planned for this topic: <a href="{rel(from_dir, post_dir(intro) / "index.html")}">“{html.escape(intro["title"])}”</a></p>'
    return '<p class="plan">What\'s planned for this topic is coming soon in the introductory post.</p>'


# ----------------------------------------------------------------- build

def main():
    if not shutil.which("pandoc"):
        sys.exit("pandoc is not installed. On a Mac: brew install pandoc")
    topics = read_manifest()
    posts = [p for t in topics for p in t["posts"] if p["published"]]
    by_slug = {}
    for p in posts:
        if p["slug"] in by_slug:
            sys.exit(f'Two posts are both called "{p["slug"]}" (lines {by_slug[p["slug"]]["line"]} and {p["line"]}); add a 4th field to rename one.')
        by_slug[p["slug"]] = p

    # 1. convert, number, collect labels from every post
    registry, dupes = {}, {}
    for p in posts:
        print(f"Converting {p['src'].relative_to(HERE)}")
        p["body"], p["abstract"] = pandoc(p["src"])
        p["dek_text"] = re.sub(r"<[^>]+>", "", p["abstract"]).strip() if p["abstract"] else ""
        number_things(p)
        for lab, info in p["labels"].items():
            if lab in registry and registry[lab]["post"] is not p:
                dupes[lab] = (registry[lab]["post"]["slug"], p["slug"])   # only a problem if something \ref's it
                continue
            registry[lab] = dict(info, post=p)

    # 2. resolve references (within a post and across posts), write pages
    old_files = set()
    built_list = HERE / ".built-files"
    if built_list.exists():
        old_files = {l for l in built_list.read_text().splitlines() if l}
    mentions = {p["slug"]: [] for p in posts}
    REF = re.compile(r'<a href="#([^"]*)"\s+data-reference-type="(\w+)"\s+data-reference="([^"]+)">.*?</a>', re.S)
    for p in posts:
        here = post_dir(p)
        def short(q):
            return q["title"].split(":")[0].strip()
        def fix_ref(m):
            kind, lab = m[2], m[3]
            r = registry.get(lab)
            if not r:
                warn(f'{p["slug"]}: \\ref{{{lab}}} does not match any label')
                return f'<span class="badref" title="No label {html.escape(lab)}">??</span>'
            if lab in dupes:
                warn(f'label "{lab}" is in both {dupes[lab][0]} and {dupes[lab][1]}; this \\ref goes to {dupes[lab][0]}. Rename one.')
            text = f'({r["num"]})' if kind == "eqref" else r["num"]
            if r["post"] is p:
                return f'<a class="xref" href="#{html.escape(lab)}">{text}</a>'
            q = r["post"]
            if p not in [x for x, _ in mentions[q["slug"]]]:
                mentions[q["slug"]].append((p, None))
            href = rel(here, post_dir(q) / "index.html") + "#" + lab
            tip = r.get("title") or r["kind"]
            return f'<a class="xref" href="{href}" title="{html.escape(tip)}">{text} in “{html.escape(short(q))}”</a>' if kind != "eqref" \
                else f'<a class="xref" href="{href}">{text} in “{html.escape(short(q))}”</a>'
        p["body"] = REF.sub(fix_ref, p["body"])
        p["abstract"] = REF.sub(fix_ref, p["abstract"])
        def fix_post(m):
            slug, text = m[1], m[2]
            q = by_slug.get(slug)
            if not q:
                warn(f'{p["slug"]}: \\postref{{{slug}}} does not match a published post')
                return f'<span class="badref">{html.escape(slug)}</span>'
            if q is not p and p not in [x for x, _ in mentions[slug]]:
                mentions[slug].append((p, None))
            label = html.escape(q["title"]) if text.strip() in ("postref:" + slug, "") else text
            return f'<a class="xref" href="{rel(here, post_dir(q) / "index.html")}">{label}</a>'
        p["body"] = re.sub(r'<a href="postref:([^"]+)">(.*?)</a>', fix_post, p["body"], flags=re.S)

    for p in posts:
        here = post_dir(p)
        here.mkdir(parents=True, exist_ok=True)
        # copy images and other local files the post uses
        for src in set(re.findall(r'(?:src|href)="(?!https?:|mailto:|#|\.\.|/)([^"]+)"', p["body"])):
            f = (p["src"].parent / src)
            if f.is_file():
                dest = here / src
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
                written.add(str(dest.relative_to(ROOT)))
                if f.suffix.lower() == ".pdf" and 'src="' + src in p["body"]:
                    warn(f'{p["slug"]}: {src} is a PDF image; browsers will not show it. Export it as .png or .svg')
            elif not src.startswith(("index.html", "../")):
                warn(f'{p["slug"]}: file {src} not found next to the source')
        t = p["topic"]
        siblings = [q for q in t["posts"] if q["published"]]
        i = siblings.index(p)
        nav = []
        if i > 0:
            q = siblings[i - 1]; nav.append(f'<a class="pn prev" href="{rel(here, post_dir(q) / "index.html")}"><small>Previous</small>{html.escape(q["title"])}</a>')
        if i + 1 < len(siblings):
            q = siblings[i + 1]; nav.append(f'<a class="pn next" href="{rel(here, post_dir(q) / "index.html")}"><small>Next</small>{html.escape(q["title"])}</a>')
        backs = ""
        if mentions[p["slug"]]:
            items = "".join(f'<li><a href="{rel(here, post_dir(q) / "index.html")}">{html.escape(q["title"])}</a></li>' for q, _ in mentions[p["slug"]])
            backs = f'<section class="mentions"><h4>Mentioned in</h4><ul>{items}</ul></section>'
        topic_link = (f'<a href="{rel(here, OUT / t["slug"] / "index.html")}">{html.escape(t["name"])}</a> · ' if t["name"] else "")
        dek = f'<blockquote class="dek">{p["abstract"]}</blockquote>' if p["abstract"] else ""
        main = f"""<div class="wrap">
<article class="article">
  <span class="when">{topic_link}{nice_date(p["date"])}</span>
  <h1>{html.escape(p["title"])}</h1>
  {dek}
  <div class="post-body">
{p["body"]}
  </div>
  {backs}
  <nav class="prevnext">{"".join(nav)}</nav>
  <p style="margin-top:2.5rem"><a class="btn" href="{rel(here, OUT / "index.html")}">All posts</a></p>
</article>
</div>"""
        write(here / "index.html", page(f'{p["title"]} — {SITE_TITLE}', here, main, p["dek_text"], KATEX))

    # 3. topic pages and the blog home page
    first = [q for q in topics[0]["posts"] if q["published"]]
    intro = first[0] if first else None
    for t in topics:
        if not t["name"]:
            continue
        d = OUT / t["slug"]
        main = f"""<div class="wrap"><section class="section">
  <p class="crumb"><a href="{rel(d, OUT / "index.html")}">Blog</a></p>
  <div class="section-head"><h1>{html.escape(t["name"])}</h1></div>
  {plan_pointer(t, d, registry, intro)}
  {post_list(t["posts"], d)}
</section></div>"""
        write(d / "index.html", page(f'{t["name"]} — Blog — {SITE_TITLE}', d, main))

    parts = []
    if first:
        parts.append(f'<section class="topic start">{post_list(first, OUT, empty="")}</section>')
    for t in topics[1:]:
        n = sum(q["published"] for q in t["posts"])
        count = f'{n} post{"" if n == 1 else "s"}' if n else ""
        parts.append(f"""<section class="topic" id="{t["slug"]}">
  <div class="topic-head"><h2><a href="{t["slug"]}/index.html">{html.escape(t["name"])}</a></h2><small>{count}</small></div>
  {plan_pointer(t, OUT, registry, intro)}
  {post_list(t["posts"], OUT)}
</section>"""
        )
    main = f"""<div class="wrap"><section class="section">
  <div class="section-head"><h1>Blog</h1><p>Thoughts on stuff, written as I work through them.</p></div>
  {"".join(parts)}
</section></div>"""
    OUT.mkdir(parents=True, exist_ok=True)
    write(OUT / "index.html", page(f"Blog — {SITE_TITLE}", OUT, main, "Posts on interpretability, learning rules, structure and dynamics, and bio × safety."))

    # remove pages from earlier builds that are no longer produced (renamed or unpublished posts)
    new_files = written
    for f in sorted(old_files - new_files):
        try:
            (ROOT / f).unlink()
        except FileNotFoundError:
            pass
        except OSError as e:
            warn(f"could not remove old file {f}: {e}")
    for d in sorted(OUT.rglob("*"), reverse=True):
        if d.is_dir() and not any(d.iterdir()):
            try:
                d.rmdir()
            except OSError:
                pass
    built_list.write_text("\n".join(sorted(new_files)) + "\n")

    (HERE / "labels.json").write_text(json.dumps(
        {lab: {"post": r["post"]["slug"], "kind": r["kind"], "number": r["num"], **({"title": r["title"]} if "title" in r else {})}
         for lab, r in sorted(registry.items())}, indent=1), encoding="utf-8")
    print(f"\nBuilt {len(posts)} post(s), {sum(1 for t in topics if t['name'])} topic page(s) into blog/.")
    print("Labels you can \\ref from any post are listed in _blog/labels.json.")
    if warnings:
        print(f"{len(warnings)} warning(s) above.")

if __name__ == "__main__":
    main()
