# Craft: honest content, copy limits, forms, links, pictures

Read in build mode before writing a page's content. Rule first, then how.

## Facts are given, never inferred

- A number, quote, name, logo, price, date, review or count the user did not give is absent. Never write "trusted by
  thousands", "4.9 stars", "10x faster", a testimonial or a logo wall to fill space. The checker flags metric-shaped
  text (`invented-metric`): confirm each with the user, then
  `website: confirm invented-metric "<the claim>" <where it came from, 24+ chars>`.
- A fact the page cannot do without (launch date, venue, price, platform): a text slot, not a guess.
  `<span class="fill" data-fill="launch-date">Launch date to be announced</span>`, muted, dashed outline. At most two a
  page; each listed in the handoff with what belongs there.
- A section the user named but gave nothing for: its heading, one honest line, one slot; or merge it into a neighbour.
  Never a block of pending rows or empty cards.
- A table row or column with nothing known: cut it, never announce it.
- A product or game that exists: show it (a real screenshot or capture the user supplies or approves). A mock only for
  something not built yet, and the handoff lists the captures to take later.
- Sample data in a demo: example.com, round numbers, the user's own field names; nothing a visitor could read as a claim.
- Stand-in pictures: a marked image slot (`data-slot="hero-art"`, its size in the handoff), never a stock photo
  posing as the real thing, never a placeholder service URL (`leftover-text`).

## Links and forms

- An unknown link target: an anchor to the section on this page that does the job (`#trailer`), and the handoff
  names the URL needed. Never an invented route.
- A form whose endpoint is unknown: empty `data-endpoint`, submit shows "Nothing was sent: this form is not connected
  yet". Never a success message for a request that did not happen (`fake-send`).
- Every control has a name a screen reader can say (`control-name`): a label, or aria-label for an icon button.

## Copy limits (taste: a project's design doc may set its own)

- Headline: at most 7 words. Section heading: at most 6. Subhead or hero line: at most 12.
- Paragraph: two short sentences. List: at most 4 items (5 for steps). Table: at most 5 rows on a landing page.
- Landing page: about 450 words in all, 6 to 9 sections (5 when the brief is thin). One idea per screen.
- The swap test: a heading that would fit a competitor's page unchanged is rewritten until it names this product.
- Buttons say the action ("Wishlist on Steam", "Read the devlog"), never "Click here", "Learn more" as a second CTA.
- Errors say what happened, why, what to do; no "Oops", no exclamation marks.
- Refuse the stock moves: "Whether you're X or Y", "It's not just X, it's Y", "Say goodbye to", "journey",
  "Reimagine", a colon title ("Speed: Redefined"), a version string as decoration.
- The user's own words (`copy: verbatim` in the brief): keep them; the copy checks become notes.
- After the page is built: the humanizer skill's pass on all visible text (code, paths, data untouched).

## Pictures and media

- Pictures take at most a third of the page below the hero, unless the page is a gallery.
- Autoplay video: muted, a poster frame, a pause control; nothing moves for a visitor who asked for reduced motion.
- Every img has alt: what it shows, or `alt=""` when it is decoration. A canvas or svg that means something has a
  label; decoration is aria-hidden.
- Give img width and height (layout does not jump), and lazy-load only below the first screen.

## Handoff (the last message of a build)

- The check's summary line, and anything waived with its reason.
- Every slot: name, size, what belongs there.
- The one piece of material that would improve the page most (a real screenshot, the actual launch date).
- Every claim kept as the user gave it, listed so they can check it.
