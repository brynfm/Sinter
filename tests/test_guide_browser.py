"""j454: the committed guide/index.html in a real browser, opened from file:. Slide keys, overflow paging, Esc back to
scroll mode, the Slides button, reduced motion, the no-script page, and no slide of the real page overflowing its frame.
One browser for the module: Edge, then Chrome, then the bundled Chromium. No Playwright or no browser -> skip
(unverified). Full tier only (tests.json target guide-browser)."""
from pathlib import Path

import pytest

PAGE = Path(__file__).resolve().parent.parent / 'guide' / 'index.html'
URI = PAGE.as_uri()
VIEWPORT = {'width': 1366, 'height': 768}  # the screenshot review's laptop size
TIMEOUT_MS = 5000
POSITION = r"() => (document.body.innerText.match(/\d+ of \d+/) || [''])[0]"
IN_SLIDES = "document.documentElement.classList.contains('slides')"
CURRENT = "document.querySelector('.slide.current')"


def _launch(playwright):
    """(browser, '') or (None, why): Edge, then Chrome, then the bundled Chromium (website_render's pattern)."""
    last = 'no browser found'
    for channel in ('msedge', 'chrome', None):
        try:
            return playwright.chromium.launch(channel=channel), ''
        except Exception as error:  # Playwright's Error, or a missing driver
            last = (str(error).strip().splitlines() or [type(error).__name__])[0]
    return None, last


@pytest.fixture(scope='module')
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip('Playwright is not installed (pip install playwright)')
    with sync_playwright() as playwright:
        launched, why = _launch(playwright)
        if launched is None:
            pytest.skip(f'no browser could start: {why}')
        yield launched
        launched.close()


@pytest.fixture
def slides(browser):
    """The page in slide mode (#slides), dark theme; page errors collected on `page.errors`."""
    context = browser.new_context(viewport=VIEWPORT, color_scheme='dark')
    context.set_default_timeout(TIMEOUT_MS)
    page = context.new_page()
    page.errors = []
    page.on('pageerror', lambda error: page.errors.append(str(error)))
    page.goto(URI + '#slides')
    page.wait_for_function(IN_SLIDES)
    yield page
    context.close()


def position(page) -> str:
    return page.evaluate(POSITION)


def total_of(page) -> int:
    return int(position(page).split(' of ')[1])


def press_until(page, key: str, expected: str) -> None:
    page.keyboard.press(key)
    page.wait_for_function(f'() => ({POSITION})() === {expected!r}')


def test_hash_opens_slide_mode(slides):
    assert slides.evaluate(IN_SLIDES) and position(slides) == f'1 of {total_of(slides)}'
    assert slides.errors == []


def test_end_home_right_left(slides):
    total = total_of(slides)
    press_until(slides, 'End', f'{total} of {total}')
    press_until(slides, 'Home', f'1 of {total}')
    press_until(slides, 'ArrowRight', f'2 of {total}')
    press_until(slides, 'ArrowLeft', f'1 of {total}')
    assert slides.errors == []


def test_page_down_scrolls_an_overflowing_slide_then_advances(slides):
    total = total_of(slides)
    press_until(slides, 'ArrowRight', f'2 of {total}')
    slides.evaluate(f"""() => {{ const slide = {CURRENT};
        for (let i = 0; i < 60; i++) {{ const p = document.createElement('p'); p.textContent = 'filler ' + i;
                                          slide.appendChild(p); }} }}""")
    slides.keyboard.press('PageDown')
    slides.wait_for_function(f'() => {CURRENT}.scrollTop > 0')
    assert position(slides) == f'2 of {total}'  # scrolled, not advanced
    for _ in range(20):
        slides.keyboard.press('PageDown')
        if position(slides) != f'2 of {total}':
            break
    assert position(slides) == f'3 of {total}'
    assert slides.errors == []


def test_escape_returns_to_that_section(slides):
    total = total_of(slides)
    press_until(slides, 'End', f'{total} of {total}')
    slides.keyboard.press('Escape')
    slides.wait_for_function(f'() => !{IN_SLIDES}')
    assert slides.evaluate("""() => { const section = [...document.querySelectorAll('main section')].pop();
        const box = section.getBoundingClientRect(); return box.top < innerHeight && box.bottom > 0; }""")
    assert slides.errors == []


def test_slides_button_then_space_advances(slides):
    slides.keyboard.press('Escape')
    slides.wait_for_function(f'() => !{IN_SLIDES}')
    slides.get_by_role('button', name='Slides').click()
    slides.wait_for_function(IN_SLIDES)
    start = position(slides)
    slides.keyboard.press('Space')
    slides.wait_for_function(f'() => ({POSITION})() !== {start!r}')
    assert slides.evaluate(IN_SLIDES) and slides.errors == []


@pytest.mark.parametrize('width', [360, 960, 1440])
def test_product_images_load_offline_with_captions_and_no_horizontal_scroll(browser, width):
    context = browser.new_context(viewport={'width': width, 'height': 790}, java_script_enabled=False, offline=True)
    try:
        page = context.new_page()
        requests = []
        page.on('request', lambda request: requests.append(request.url))
        page.goto(URI)
        assert all(url == URI or url.startswith('data:image/png;base64,') for url in requests)
        assert page.locator('figure.screen').count() == 3
        assert page.locator('figure.screen').evaluate_all("""figures => figures.every(figure => {
          const image = figure.querySelector('img')
          const rect = image.getBoundingClientRect()
          return image.complete && image.naturalWidth > 0 && image.alt.length > 15 &&
            rect.width > 0 && rect.left >= 0 && rect.right <= innerWidth + 1 &&
            figure.querySelector('figcaption').innerText.length > 12
        })""")
    finally:
        context.close()


@pytest.mark.parametrize(('width', 'expanded'), [(320, False), (959, False), (960, True), (1440, True)])
def test_story_precedes_fold_and_contents_work_with_a_keyboard(browser, width, expanded):
    page = browser.new_page(viewport={'width': width, 'height': 800}, offline=True)
    try:
        page.goto(URI)
        contents = page.locator('nav details')
        assert contents.evaluate('node => node.open') == expanded
        assert page.locator('main p').first.bounding_box()['y'] < 300
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        if not expanded:
            contents.locator('summary').focus()
            page.keyboard.press('Enter')
        link = contents.get_by_role('link', name='Installing', exact=True)
        link.focus()
        page.keyboard.press('Enter')
        page.wait_for_url(URI + '#installing')
        assert page.locator('#installing').bounding_box()['y'] < 10
    finally:
        page.close()


def test_no_slide_of_the_real_page_overflows_its_frame(slides):
    total = total_of(slides)
    overflowing = []
    for number in range(1, total + 1):
        if number > 1:
            press_until(slides, 'ArrowRight', f'{number} of {total}')
        sizes = slides.evaluate(f'() => [{CURRENT}.scrollHeight, {CURRENT}.clientHeight]')
        if sizes[0] > sizes[1] + 1:
            title = slides.evaluate(f"() => {CURRENT}.querySelector('h2, .slide-title').textContent")
            overflowing.append(f'{number}: {title} ({sizes[0]} > {sizes[1]})')
    assert overflowing == []


def test_reduced_motion_has_no_transitions(browser):
    context = browser.new_context(viewport=VIEWPORT, reduced_motion='reduce')
    try:
        page = context.new_page()
        page.goto(URI + '#slides')
        page.wait_for_function(IN_SLIDES)
        moving = page.evaluate("""() => [...document.querySelectorAll('*')]
            .map(element => getComputedStyle(element).transitionDuration)
            .filter(duration => duration.split(',').some(part => parseFloat(part) > 0))""")
        assert moving == []
    finally:
        context.close()


def test_without_script_switch_hidden_and_every_section_shown(browser):
    context = browser.new_context(viewport=VIEWPORT, java_script_enabled=False)
    try:
        page = context.new_page()
        page.goto(URI)
        assert not page.get_by_role('button', name='Slides').is_visible()
        assert not page.locator('.slide-controls').is_visible()  # [hidden] beats its display: flex
        assert page.evaluate("[...document.querySelectorAll('main section')].every(section => section.offsetHeight > 0)")
    finally:
        context.close()
