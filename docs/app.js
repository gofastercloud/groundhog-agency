// groundhog-agency interactive docs — Header scroll state, restrained Three.js backdrop,
// scroll reveals, demo tab switcher, copy buttons, and interactive 6-stage pipeline infographic.

import { mountInfographic } from './infographic.js';

const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/* ── 0. Header Scroll Separation ────────────────────────────────────────── */
const siteHeader = document.getElementById('site-header');
function syncHeaderScroll() {
  if (!siteHeader) return;
  siteHeader.classList.toggle('scrolled', window.scrollY > 16);
}
window.addEventListener('scroll', syncHeaderScroll, { passive: true });
syncHeaderScroll();

/* ── 1. Restrained Three.js Backdrop (Sibling Peach + Teal) ─────────────── */
async function initThreeScene() {
  if (prefersReducedMotion) return;
  const canvas = document.getElementById('bg-canvas');
  if (!canvas) return;

  try {
    const THREE = await import('three');
    const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(window.innerWidth, window.innerHeight);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(48, window.innerWidth / window.innerHeight, 0.1, 100);
    camera.position.z = 18;

    const root = new THREE.Group();
    scene.add(root);

    const torus = new THREE.Mesh(
      new THREE.TorusGeometry(6.8, 0.03, 14, 120),
      new THREE.MeshBasicMaterial({ color: 0xfab387, transparent: true, opacity: 0.22 }),
    );
    torus.rotation.x = 0.72;
    torus.rotation.y = -0.3;
    root.add(torus);

    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(8.9, 0.018, 12, 120),
      new THREE.MeshBasicMaterial({ color: 0x94e2d5, transparent: true, opacity: 0.14 }),
    );
    ring.rotation.x = 1.12;
    ring.rotation.y = 0.38;
    root.add(ring);

    const starCount = 140;
    const positions = new Float32Array(starCount * 3);
    for (let i = 0; i < starCount; i++) {
      positions[i * 3] = (Math.random() - 0.5) * 38;
      positions[i * 3 + 1] = (Math.random() - 0.5) * 26;
      positions[i * 3 + 2] = (Math.random() - 0.5) * 20 - 5;
    }
    const starGeo = new THREE.BufferGeometry();
    starGeo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const stars = new THREE.Points(
      starGeo,
      new THREE.PointsMaterial({ color: 0xa6adc8, size: 0.06, transparent: true, opacity: 0.32 }),
    );
    scene.add(stars);

    let mouseX = 0;
    let mouseY = 0;
    window.addEventListener(
      'pointermove',
      (e) => {
        mouseX = (e.clientX / window.innerWidth - 0.5) * 1.1;
        mouseY = (e.clientY / window.innerHeight - 0.5) * 0.8;
      },
      { passive: true },
    );

    window.addEventListener('resize', () => {
      camera.aspect = window.innerWidth / window.innerHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(window.innerWidth, window.innerHeight);
    });

    const clock = new THREE.Clock();
    function animate() {
      requestAnimationFrame(animate);
      const t = clock.getElapsedTime();
      root.rotation.y += (mouseX * 0.25 - root.rotation.y) * 0.025;
      root.rotation.x += (mouseY * 0.18 - root.rotation.x) * 0.025;
      torus.rotation.z = t * 0.1;
      ring.rotation.z = -t * 0.07;
      stars.rotation.y = t * 0.01;
      renderer.render(scene, camera);
    }
    animate();
  } catch {
    // Graceful fallback when offline or WebGL unavailable.
  }
}

/* ── 2. Subtle Scroll Reveals ───────────────────────────────────────────── */
function initScrollReveals() {
  const targets = document.querySelectorAll('.reveal');
  if (prefersReducedMotion || !('IntersectionObserver' in window)) return;

  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.remove('reveal-pending');
          entry.target.classList.add('reveal-visible');
          observer.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.08, rootMargin: '0px 0px -24px 0px' },
  );

  targets.forEach((el) => {
    const rect = el.getBoundingClientRect();
    if (rect.top > window.innerHeight * 0.92) {
      el.classList.add('reveal-pending');
      observer.observe(el);
    }
  });
}

/* ── 3. Demo Tab Switcher ───────────────────────────────────────────────── */
const tabs = Array.from(document.querySelectorAll('.demo-tab[role="tab"]'));
const panels = Array.from(document.querySelectorAll('.demo-panel[role="tabpanel"]'));

function activateTab(selected) {
  const targetId = selected.getAttribute('aria-controls');
  tabs.forEach((tab) => {
    const isSelected = tab === selected;
    tab.setAttribute('aria-selected', String(isSelected));
    tab.tabIndex = isSelected ? 0 : -1;
  });
  panels.forEach((panel) => {
    const active = panel.id === targetId;
    panel.hidden = !active;
    const vid = panel.querySelector('video');
    if (vid && !active) vid.pause();
  });
}

tabs.forEach((tab) => {
  tab.addEventListener('click', () => activateTab(tab));
  tab.addEventListener('keydown', (event) => {
    const idx = tabs.indexOf(tab);
    if (event.key === 'ArrowRight') {
      event.preventDefault();
      const next = tabs[(idx + 1) % tabs.length];
      activateTab(next);
      next.focus();
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      const prev = tabs[(idx - 1 + tabs.length) % tabs.length];
      activateTab(prev);
      prev.focus();
    }
  });
});

/* ── 4. Copy Helpers ────────────────────────────────────────────────────── */
document.querySelectorAll('[data-copy-target]').forEach((btn) => {
  btn.addEventListener('click', async () => {
    const targetId = btn.getAttribute('data-copy-target');
    const target = targetId ? document.getElementById(targetId) : null;
    if (!target) return;
    const text = (target.textContent || '').trim();
    try {
      await navigator.clipboard.writeText(text);
      const original = btn.textContent;
      btn.textContent = 'Copied ✓';
      btn.classList.add('copied');
      window.setTimeout(() => {
        btn.textContent = original;
        btn.classList.remove('copied');
      }, 1800);
    } catch {
      btn.textContent = 'Copy manually';
    }
  });
});

/* ── Boot ───────────────────────────────────────────────────────────────── */
initThreeScene();
initScrollReveals();
mountInfographic(document.getElementById('agency-infographic-root'), { prefersReducedMotion });
