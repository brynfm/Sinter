# Design checks: what each means and what fixes it

`python <skill folder>/check.py design <folder>`. hard = correctness, access or honesty: fix the cause, never waivable. taste = a house rule against
the generated look: fix, or waive with a reason about this page. warn = suspected: look, then fix or confirm.
Render checks run only with `--render` (Playwright for Python and a browser: Claude Code, where installed). None
in chat: not run there; say so in the result.

## Hard

- `transition-all` hard: `transition: all` animates every property, layout included. Fix: name the properties (`transition: opacity .2s, transform .2s`).
- `reduced-motion` hard: animation or moving transitions with no `prefers-reduced-motion` rule. Fix: `@media (prefers-reduced-motion: reduce)` turns them off or to a fade.
- `focus-removed` hard: the focus outline removed with nothing in its place. Fix: a `:focus-visible` outline or ring.
- `hidden-until-js` hard: content hidden at rest (opacity 0) until a script reveals it: without the script it never shows. Fix: hide only under a `.js` class the script sets, or a CSS animation that ends visible.
- `hero-vh` hard: hero height in `vh` jumps on phones as the address bar moves. Fix: `svh`/`dvh` after the `vh` fallback, or content height.
- `svg-label` hard: an svg or canvas that means something has no label. Fix: `role="img"` + `aria-label`, a `<title>`, or `aria-hidden="true"` when decorative.
- `autoplay-muted` hard: autoplay video without `muted` (browsers block it). Fix: `muted playsinline`, a poster, a pause control.
- `control-name` hard: a field, link or button a screen reader cannot name. Fix: a label, visible text, or `aria-label` on an icon button.
- `zoom-blocked` hard: the viewport stops pinch zoom. Fix: drop `user-scalable=no` and `maximum-scale`.
- `img-alt` hard: an img without alt. Fix: what it shows, or `alt=""` for decoration.
- `lang` hard: `<html>` without `lang`. Fix: the page's language.
- `placeholder-names` hard: Jane Doe, John Smith, lorem ipsum, Acme in visible text. Fix: real content or a marked slot (craft.md).
- `leftover-text` hard: text the build left: `{{`, `[object Object]`, TODO, FILL ME, a bare undefined or NaN, a placeholder image service. Fix: the real value or a slot.
- `overflow` hard (render): the page scrolls sideways at a width (WARN when `overflow-x: hidden` on html or body clips it instead: content is cut off, not scrollable). Fix: the element named; `min-width: 0` on flex/grid children, `max-width: 100%` on media.
- `contrast` hard (render): text below 4.5:1 (3:1 for large text) against its background. Fix: darker or lighter text or background, from the tokens. Only the light scheme renders: check dark by eye.
- `two-sticky` hard (render): two bars stuck to the top eat the screen. Fix: one sticky bar.
- `script-error` hard (render): a script threw while the page loaded (WARN offline when an external script was blocked). Fix: the error named, or `--render-url`; not rendered: read the script for an error by eye.

## Warn

- `focus-default` warn: no focus style of the page's own; the browser's ring shows. Fix: a `:focus-visible` style in the page's colours, or confirm.
- `wide-100vw` warn: `100vw` counts the scrollbar and often overflows. Fix: `100%`; render's overflow check confirms, else check by eye in a browser.
- `leftover-tbd` warn: TBD in visible text. Fix: a slot "to be announced" with what is pending, or confirm.
- `invented-metric` warn: a number shaped like a marketing claim (10x faster, trusted by 10,000+). Fix: remove it unless the user gave it; then confirm with where it came from.
- `fake-send` warn: a form that shows success without sending anything. Fix: a real endpoint, or "Nothing was sent: this form is not connected yet".
- `js-rendered` warn: the page is an empty shell until JavaScript runs: content checks skipped. Fix: `--render` where it runs (checks the rendered page); not rendered: skipped, not passed: say so in the result and walk the markup built in the JS strings by eye. For search, pre-render.
- `console-error` warn (render): a console error or failed request on load. Fix: the request or error named, or confirm when third-party.
- `contrast-unsure` warn (render): text over an image, gradient or video: contrast cannot be measured. Fix: look at the screenshot, else check by eye in a browser; a scrim or solid backing if hard to read.
- `render-stopped` warn (render): the time cap ran out; pages named were not rendered. Fix: check them on their own.

## Taste

- `layout-animation` taste: a transition or animation on width, height, top, left or grid tracks. Fix: animate transform and opacity; waive for an accordion that must.
- `focus-ring-fade` taste: the focus ring fades in. Fix: no transition on outline or box-shadow at focus.
- `body-overflow-hidden` taste: `overflow-x: hidden` on html or body hides a sideways scroll instead of fixing it. Fix: find the wide element (render's overflow check, else by eye in a browser); remove the rule.
- `caps-line-height` taste: uppercase headings set under line-height 1: wrapped lines collide. Fix: line-height 1 or more, or keep the caps to one line.
- `colour-literal` taste: a raw colour or font in a rule when the project has its own colour tokens. Fix: `var(--token)`; a new colour becomes a token first.
- `pure-black-white` taste: pure #000 or #fff text or surface: harsh, reads generated. Fix: a near-black and an off-white from the palette.
- `ai-gradient` taste: the generated look's gradient: purple to blue, purple to pink, cyan on dark. Fix: one hue's ramp, or a flat colour from the brand.
- `gradient-text` taste: text filled with a gradient. Fix: solid text; put colour in a mark or an underline.
- `stock-palette` taste: framework default colours (Tailwind's slate, indigo, violet, blue) as the brand. Fix: the project's own palette.
- `card-in-card` taste: a card nested in a card: boxes for the sake of boxes. Fix: one level of container; spacing does the grouping.
- `display-font` taste: Inter, Roboto, Poppins, Arial, Helvetica, system UI as the display face. Fix: a face chosen for this brand; waive when the brand uses one of these.
- `font-count` taste: more than three font families. Fix: one or two, plus a monospace when code is shown.
- `fake-chrome` taste: a drawn browser bar or window dots around a screenshot. Fix: the screenshot alone, or a real capture.
- `copy-buzzwords` taste: seamless, cutting-edge, world-class, game-changer and the like. Fix: say what it does, specifically.
- `copy-dashes` taste: em or en dashes between words in visible text. Fix: a full stop, comma, colon or brackets; waive if the brand writes with dashes.
- `copy-cadence` taste: "Not X. Y." three or more times. Fix: state the point plainly.
- `template-punctuation` taste: 3+ middle-dot separators in a line (not footer, byline), arrows ending links and buttons (not breadcrumb, pagination, nav). Fix: plain text; the link is the affordance.
- `emoji-icon` taste: emoji as icons in headings, buttons, lists, nav. Fix: real icons (svg) or none.
- `word-budget` taste: landing page over budget: h1 over 7 words, hero line over 12, page over 450 words (nav, footer not counted). Fix: cut (craft.md copy limits).
- `hero-fold` taste (render): at 1280x800 the headline or the first call to action sits below the fold. Fix: a shorter hero, or waive when key art or a trailer leads on purpose.
- `wide-text` taste (render): at 1920 a paragraph, heading, list item or quote of 4+ words has a line over 1600 px, or hero text hugs the edge. Fix: a max-width, gutters of 120 px or more.
- `screen-words` taste (render): more than about 95 words inside one screen height at 1440. Fix: cut, or split into sections.

## Judged (no check: walk these against the 375 and 1280 screenshots, or the code when there are none; for an internal app skip the signature, competitor and fold items)

- Could this page belong to a competitor unchanged? Rewrite the headline and the signature until it could not.
- One idea per screen; the signature on the first screen; nothing decorative that does not serve the brief.
- Does the layout look like a template: three equal icon cards, a centred hero over a gradient, a logo wall, a stat row?
- Is every picture real or a marked slot; does any mock pose as the real product?
- Eyebrow labels over every heading, tracked capitals, middle dots between labels, arrows on every link: cut.
- Does each section earn its place?
