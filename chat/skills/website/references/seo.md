# SEO checks: what each means and what fixes it

`python <skill folder>/check.py seo <built site folder> [--base <path prefix>] [--url <live base>]` (`--url`: Claude Code only, on the user's yes). FAIL = broken for search or sharing;
WARN = a heuristic (lengths, missing extras): look, fix or confirm. Lists that go stale (retired structured data
types, AI crawler names) live in `data/seo-lists.json` with their `checked` date: past a year, check them first.

- `title` seo: every page has a title (FAIL when missing); 30-60 characters, unique across pages (WARN). Fix: name the page, then the site.
- `description` seo: meta description present, 120-160 characters, unique, not opening with the title. Fix: one plain sentence on what the page offers.
- `h1-one` seo: exactly one h1. Fix: one headline; demote the rest.
- `heading-skip` seo: no heading level skipped (h2 to h4). Fix: use the next level, style it as needed.
- `canonical` seo: a canonical link, absolute. Fix: `<link rel="canonical" href="https://site/page">`.
- `canonical-noindex` seo: noindex with a canonical pointing elsewhere: contradictory (FAIL). Fix: keep one of them.
- `noindex` seo: the page asks not to be indexed. Fix: remove it unless intended.
- `lang` seo: `<html lang>` set. Fix: `lang="en"` or the page's language.
- `viewport` seo: a meta viewport. Fix: `width=device-width, initial-scale=1`.
- `og` seo: og:title, og:description, og:image (absolute), og:url for link previews. Fix: add them; image 1200x630.
- `twitter-card` seo: twitter:card set. Fix: `summary_large_image` with the og tags.
- `img-alt` seo: every img has alt (FAIL when missing; `alt=""` for decoration). Fix: say what it shows.
- `img-alt-weak` seo: alt is a file name or a generic word. Fix: describe the picture.
- `img-dims` seo: img has width and height. Fix: the image's real size, so the layout does not jump.
- `links-internal` seo: a link to a file the site lacks (FAIL), or to an anchor that is missing (WARN). Fix: the right path or id.
- `jsonld` seo: structured data parses, has a schema.org @context and an @type, holds no placeholder text and no retired type (FAIL); FAQPage no longer earns rich results (WARN). Fix: correct or remove the block.
- `server-rendered` seo: a page that is an empty shell until JavaScript runs (FAIL under 50 words with a shell marker; WARN under 150 with a shell marker or a client bundle: `type="module"`, a hashed or bundle script; a short static page passes). Fix: pre-render or a static build.
- `robots` seo: robots.txt exists and parses; `Disallow: /` for every crawler blocks the site (FAIL); Sitemap lines absolute. Fix: allow what should be found.
- `ai-crawlers` seo: a named AI search crawler blocked from the whole site. Fix: allow search crawlers; block only training ones if the user wants.
- `sitemap` seo: sitemap.xml valid, within limits, every listed URL a page the site has (FAIL); lastmod dates valid and not all identical, every page listed (WARN). Fix: regenerate it from the build.
- `llms` seo: only when llms.txt exists: a title line, a link, some text. Search engines give it no weight.
- `robots-status` seo, with --url only (network; never in chat): robots.txt answers (5xx FAIL: crawlers stop). Fix: serve it.
- `sitemap-status` seo, with --url only (network; never in chat): the sitemap and its listed pages answer 200. Fix: the host's routes.
- `llms-status` seo, with --url only (network; never in chat): llms.txt answers when the folder has one. Fix: deploy it.
- `soft-404` seo, with --url only (network; never in chat): a missing page answers 200. Fix: the host returns 404 for unknown paths.
- `x-robots-noindex` seo, with --url only (network; never in chat): the home page's headers say noindex. Fix: the host's header config.
- `redirect-chain` seo, with --url only (network; never in chat): more than one redirect hop, or a redirect to another host. Fix: link the final URL.
