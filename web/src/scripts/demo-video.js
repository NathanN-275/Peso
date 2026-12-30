const demoVideo = document.querySelector('#peso-demo-video');

if (demoVideo) {
  const attachVideoSource = () => {
    const source = demoVideo.dataset.src;

    if (source && !demoVideo.getAttribute('src')) {
      demoVideo.src = source;
      demoVideo.load();
    }
  };

  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  if (reducedMotion.matches) {
    attachVideoSource();
  } else if ('IntersectionObserver' in window) {
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry?.isIntersecting && entry.intersectionRatio >= 0.25) {
          attachVideoSource();
          void demoVideo.play().catch(() => {
            // Browser autoplay policies may require the visitor to use the controls.
          });
        } else {
          demoVideo.pause();
        }
      },
      { threshold: [0, 0.25] },
    );

    observer.observe(demoVideo);
  } else {
    attachVideoSource();
  }
}


const heroFootage = document.querySelector('.hero-footage');
const toggle = document.querySelector('.hero-motion-toggle');
if (heroFootage && toggle) {
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let allowPlayback = !motion.matches;
  let visible = false;
  const syncLabel = () => {
    toggle.textContent = heroFootage.paused ? 'Play preview' : 'Pause preview';
  };
  const syncVideo = () => {
    if (!visible || !allowPlayback) {
      heroFootage.pause();
      return;
    }
    if (!heroFootage.src) heroFootage.src = heroFootage.dataset.heroSrc;
    void heroFootage.play().catch(syncLabel);
  };
  toggle.hidden = false;
  syncLabel();
  heroFootage.addEventListener('play', syncLabel);
  heroFootage.addEventListener('pause', syncLabel);
  toggle.addEventListener('click', () => {
    allowPlayback = heroFootage.paused;
    visible = true;
    syncVideo();
  });
  motion.addEventListener('change', () => {
    allowPlayback = !motion.matches;
    syncVideo();
  });
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      syncVideo();
    }).observe(heroFootage);
  }
}

const walkthrough = document.querySelector('.walkthrough-video');
const playButton = document.querySelector('.watch-button');
if (walkthrough && playButton) {
  playButton.hidden = false;
  walkthrough.addEventListener('play', () => { playButton.hidden = true; });
  playButton.addEventListener('click', () => {
    walkthrough.focus();
    void walkthrough.play().catch(() => { playButton.hidden = true; });
  });
}
