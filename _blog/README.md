# Blog sources

Everything here is the *source* of the blog. Folders starting with `_` are not
published by GitHub Pages; the site only serves the generated `blog/` folder.

## Add a post

1. Write it as a `.tex` (or `.md`) file in the topic's folder, e.g. `_blog/interp/sae-love.tex`.
   Start from `TEMPLATE.tex`. Images go next to the file.
2. In `posts.txt`, give its line a date and the file:
   `My biased view of interpretability pt 2: SAEs and why I love them | 2026-12-28 | interp/sae-love.tex`
3. Run `python3 _blog/build.py` from the website folder (needs pandoc: `brew install pandoc`).
4. Open `blog/index.html` in a browser to check it, then commit and push.

The post's address comes from its file name: `blog/interp/sae-love/`.
Add a 4th field in posts.txt to choose a different one.

## Cross-references

- `\label{...}` on sections, equations and figures; `\ref{...}` / `\eqref{...}` to point at them.
- References work **across posts**: a `\ref` to a label in another post links there,
  and that post gets a "Mentioned in" list at the bottom.
- Keep labels unique across the blog (prefix them per post). `labels.json` lists them all.
- `\postref{file-name}` links a whole post.

## Add a topic

Add a `## Topic name` line in `posts.txt`. It gets its own page at `blog/<topic-name>/`.
