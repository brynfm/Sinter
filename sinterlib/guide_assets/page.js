// Guide page slide mode (plain ES2017, no libraries). Without this script the page is scroll mode only and the
// switch stays hidden. Slides = every main .slide in order; position computed here, never in the HTML.
(() => {
  'use strict';
  const FRAME_WIDTH = 960;
  const FRAME_HEIGHT = 540;
  const GAP = 16;
  const root = document.documentElement;
  const slides = Array.from(document.querySelectorAll('main .slide'));
  const header = document.querySelector('header');
  const modeSwitch = document.getElementById('mode-switch');
  const controls = document.querySelector('.slide-controls');
  const previousButton = document.getElementById('previous-slide');
  const nextButton = document.getElementById('next-slide');
  const position = document.getElementById('slide-position');
  const progress = document.getElementById('slide-progress-fill');
  if (!slides.length || !modeSwitch || !controls) {
    return;
  }
  let current = 0;

  const inSlides = () => root.classList.contains('slides');

  // Fit the frame between header and controls, centred; tokens keep their px sizes inside it.
  function place() {
    const slide = slides[current];
    const top = header.getBoundingClientRect().bottom + GAP;
    const bottom = controls.getBoundingClientRect().top - GAP;
    const width = Math.max(window.innerWidth - 2 * GAP, 1);
    const height = Math.max(bottom - top, 1);
    const scale = Math.min(width / FRAME_WIDTH, height / FRAME_HEIGHT);
    slide.style.transform = 'scale(' + scale + ')';
    slide.style.left = (window.innerWidth - FRAME_WIDTH * scale) / 2 + 'px';
    slide.style.top = top + (height - FRAME_HEIGHT * scale) / 2 + 'px';
  }

  function show(index) {
    const next = Math.max(0, Math.min(slides.length - 1, index));
    slides[current].classList.remove('current');
    slides[current].removeAttribute('style');
    current = next;
    slides[current].classList.add('current');
    slides[current].scrollTop = 0;
    position.textContent = current + 1 + ' of ' + slides.length;
    progress.style.width = ((current + 1) / slides.length) * 100 + '%';
    previousButton.disabled = current === 0;
    nextButton.disabled = current === slides.length - 1;
    place();
  }

  // The first slide still on screen in scroll mode: slide mode starts where the reader is.
  function slideInView() {
    const found = slides.findIndex((slide) => slide.getBoundingClientRect().bottom > 0);
    return found < 0 ? 0 : found;
  }

  function enter(index) {
    root.classList.add('slides');
    modeSwitch.setAttribute('aria-pressed', 'true');
    controls.hidden = false;
    history.replaceState(null, '', '#slides');
    show(index);
  }

  // Back to scroll mode at the section of the slide shown.
  function leave() {
    const section = slides[current].closest('section');
    slides[current].classList.remove('current');
    slides[current].removeAttribute('style');
    root.classList.remove('slides');
    modeSwitch.setAttribute('aria-pressed', 'false');
    controls.hidden = true;
    history.replaceState(null, '', '#' + section.id);
    section.scrollIntoView();
  }

  // PageDown / Space: scroll an overflowing frame first, advance at its end. PageUp / Shift+Space: the reverse.
  function forward() {
    const slide = slides[current];
    if (slide.scrollTop + slide.clientHeight < slide.scrollHeight - 1) {
      slide.scrollTop += slide.clientHeight * 0.9;
    } else {
      show(current + 1);
    }
  }

  function back() {
    const slide = slides[current];
    if (slide.scrollTop > 0) {
      slide.scrollTop -= slide.clientHeight * 0.9;
    } else {
      show(current - 1);
    }
  }

  const KEYS = {
    ArrowRight: () => show(current + 1),
    ArrowLeft: () => show(current - 1),
    Home: () => show(0),
    End: () => show(slides.length - 1),
    PageDown: forward,
    PageUp: back,
    Escape: leave,
  };

  document.addEventListener('keydown', (event) => {
    if (!inSlides() || event.altKey || event.ctrlKey || event.metaKey) {
      return;
    }
    if (event.key === ' ') {
      if (event.target.closest && event.target.closest('button')) {
        return; // Space presses a focused button
      }
      event.preventDefault();
      (event.shiftKey ? back : forward)();
      return;
    }
    const action = KEYS[event.key];
    if (action) {
      event.preventDefault();
      action();
    }
  });

  // An in-page link in slide mode goes to the slide holding its target.
  document.addEventListener('click', (event) => {
    const link = event.target.closest && event.target.closest('a[href^="#"]');
    if (!link || !inSlides()) {
      return;
    }
    const target = document.getElementById(link.getAttribute('href').slice(1));
    const slide = target && (target.closest('.slide') || target.querySelector('.slide'));
    if (slide) {
      event.preventDefault();
      show(slides.indexOf(slide));
    }
  });

  modeSwitch.addEventListener('click', () => (inSlides() ? leave() : enter(slideInView())));
  previousButton.addEventListener('click', () => show(current - 1));
  nextButton.addEventListener('click', () => show(current + 1));
  window.addEventListener('resize', () => {
    if (inSlides()) {
      place();
    }
  });
  window.addEventListener('hashchange', () => {
    if (location.hash === '#slides' && !inSlides()) {
      enter(slideInView());
    }
  });

  modeSwitch.hidden = false;
  if (location.hash === '#slides') {
    enter(0);
  }
})();
