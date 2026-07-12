#!/usr/bin/env python3
"""
cgMLST GUI — NiceGUI skeleton (improved foundation)

Run:
    python -m gui.app

This version has:
- Better UI architecture (persistent content container)
- Real AccountManager integration with persistence
- Improved Google OAuth dialog (clickable link + clear steps + code input)
- Platform status
"""
from __future__ import annotations

import subprocess
import threading
import webbrowser
from datetime import datetime
from pathlib import Path

from nicegui import ui, app

from gui.config import NICEGUI_HOST, NICEGUI_PORT, PROJECT_ROOT
from gui.models import AccountProfile
from gui.services.platform import get_platform_info, detect_venv, is_wsl
from gui.services.account_manager import AccountManager
from gui.services.tool_installer import ToolInstaller
from gui.services.venv_manager import VenvManager, REQUIRED_PACKAGES
from gui.services.schema_prep import SchemaPrepService

# -----------------------------------------------------------------------------
# Services
# -----------------------------------------------------------------------------
account_manager = AccountManager()
tool_installer = ToolInstaller()
venv_manager = VenvManager()
schema_prep = SchemaPrepService()

# -----------------------------------------------------------------------------
# Scientific Theme — Microbiology / Genetics / Epidemiology
# (added with shared=True because of @ui.page usage)
# -----------------------------------------------------------------------------
ui.add_head_html('''
<!-- Three.js for holographic 3D visualizations -->
<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>
<style>
:root {
  --sci-bg: #0B1120;
  --sci-surface: #1E2937;
  --sci-surface-2: #334155;
  --sci-accent: #14B8A6;      /* DNA teal */
  --sci-accent-2: #0D9488;
  --sci-dna: #5EEAD4;
  --sci-epi: #F97316;         /* Outbreak / epidemiology orange */
  --sci-text: #E0F2FE;
  --sci-muted: #64748B;
  --sci-success: #10B981;
  --sci-warning: #F59E0B;
}

/* === HIGH-CLASS FUTURISTIC BACKGROUND === */
/* Premium sci-fi genetic / data analysis console.
   Best practices: layered effects, GPU-accelerated transforms, subtle motion,
   depth, micro-interactions, respects reduced-motion, high readability. */
body {
  background: #02040A;
  color: var(--sci-text);
  font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}

.scientific-bg {
  background-color: #02040A;
  position: relative;
  overflow: hidden;
  /* Elegant fine grid */
  background-image:
    linear-gradient(rgba(20, 184, 166, 0.018) 1px, transparent 1px),
    linear-gradient(90deg, rgba(20, 184, 166, 0.018) 1px, transparent 1px);
  background-size: 22px 22px;
}

/* ============================================
   PREMIUM FUTURISTIC BACKGROUND EFFECTS
   Best modern web practices 2025-2026:
   - Layered depth with different animation timings
   - GPU accelerated (transform, opacity, filter)
   - Mouse parallax via CSS vars
   - Extremely subtle so it never fights content
   - respects prefers-reduced-motion
   ============================================ */

:root {
  --mouse-x: 50;
  --mouse-y: 50;
}

/* Aurora / Nebula soft drifting color fields (very subtle, cinematic) */
.scientific-bg::before {
  content: '';
  position: absolute;
  inset: 0;
  background:
    radial-gradient(ellipse 80% 60% at 15% 25%, rgba(20, 184, 166, 0.07) 0%, transparent 60%),
    radial-gradient(ellipse 70% 50% at 85% 70%, rgba(94, 234, 212, 0.05) 0%, transparent 55%),
    radial-gradient(ellipse 90% 70% at 60% 15%, rgba(52, 211, 153, 0.04) 0%, transparent 65%);
  background-size: 140% 120%, 110% 100%, 160% 130%;
  animation: aurora-drift 38s ease-in-out infinite;
  z-index: 0;
  pointer-events: none;
  mix-blend-mode: screen;
  filter: blur(1px);
}

.scientific-bg::after {
  content: '';
  position: absolute;
  inset: 0;
  /* Fine grid + very elegant scanlines */
  background-image:
    linear-gradient(rgba(20, 184, 166, 0.016) 1px, transparent 1px),
    linear-gradient(90deg, rgba(20, 184, 166, 0.016) 1px, transparent 1px),
    repeating-linear-gradient(
      0deg,
      transparent,
      transparent 1.5px,
      rgba(255,255,255,0.0025) 1.5px,
      rgba(255,255,255,0.0025) 2.5px
    );
  background-size: 24px 24px, 24px 24px, 100% 3px;
  z-index: 1;
  pointer-events: none;
  animation: scanline-move 14s linear infinite;
}

@keyframes aurora-drift {
  0%, 100% { background-position: 15% 25%, 85% 70%, 60% 15%; }
  25% { background-position: 22% 32%, 78% 65%, 55% 22%; }
  50% { background-position: 18% 18%, 88% 78%, 72% 12%; }
  75% { background-position: 28% 38%, 72% 58%, 48% 28%; }
}

@keyframes scanline-move {
  0% { background-position: 0 0; }
  100% { background-position: 0 24px; }
}

/* Enhanced holographic DNA helix (right side) - more dynamic + mouse parallax */
.scientific-bg .dna-helix-layer {
  position: absolute;
  top: 0;
  right: 0;
  width: 540px;
  height: 100%;
  z-index: 2;
  pointer-events: none;
  opacity: 0.68;
  background-image:
    /* Main left strand */
    linear-gradient(transparent 22%, rgba(20,184,166,0.13) 25%, transparent 28%),
    linear-gradient(transparent 22%, rgba(94,234,212,0.065) 25%, transparent 28%),
    /* Main right strand */
    linear-gradient(transparent 38%, rgba(20,184,166,0.12) 41%, transparent 44%),
    linear-gradient(transparent 38%, rgba(94,234,212,0.055) 41%, transparent 44%),
    /* Base pairs with breathing */
    linear-gradient(transparent 54%, rgba(20,184,166,0.095) 56%, transparent 59%),
    linear-gradient(transparent 54%, rgba(94,234,212,0.05) 56%, transparent 59%);
  background-size: 100% 14.5px;
  animation: helix-pulse 6.5s ease-in-out infinite, helix-drift 19s linear infinite;
  mask-image: linear-gradient(180deg, transparent 2%, black 10%, black 90%, transparent 98%);
  /* Mouse parallax */
  transform: translate(
    calc((var(--mouse-x) - 50) * -0.018px),
    calc((var(--mouse-y) - 50) * -0.012px)
  );
  transition: transform 0.6s cubic-bezier(0.23, 1, 0.32, 1);
}

/* Subtle vertical data streams (flowing energy / sequence data) */
.scientific-bg .data-streams {
  position: absolute;
  inset: 0;
  z-index: 3;
  pointer-events: none;
  background-image:
    linear-gradient(180deg,
      transparent 0%,
      rgba(20,184,166,0.035) 18%,
      transparent 22%,
      transparent 38%,
      rgba(94,234,212,0.025) 52%,
      transparent 56%,
      transparent 72%,
      rgba(20,184,166,0.03) 85%,
      transparent 100%);
  background-size: 100% 180px;
  animation: data-flow 13s linear infinite;
  opacity: 0.6;
}

@keyframes helix-pulse {
  0%, 100% { opacity: 0.72; }
  50% { opacity: 0.95; }
}

@keyframes helix-drift {
  0% { background-position: 0 0; }
  100% { background-position: 0 180px; }
}

@keyframes data-flow {
  0% { background-position: 0 0; }
  100% { background-position: 0 180px; }
}

/* Premium scientific cards with holographic effect */
.scientific-card {
  background: var(--sci-surface);
  border: 1px solid var(--sci-surface-2);
  border-left: 5px solid var(--sci-accent);
  border-radius: 6px;
  transition: all 0.25s cubic-bezier(0.23, 1, 0.32, 1);
  position: relative;
  overflow: hidden;
  box-shadow: 0 4px 6px -1px rgb(0 0 0 / 0.1);
  /* Holographic double border */
  border-image: linear-gradient(to bottom, var(--sci-accent), transparent) 1;
}

/* Holographic double border + glow */
.scientific-card::before {
  content: '';
  position: absolute;
  inset: 0;
  border: 1px solid rgba(20, 184, 166, 0.12);
  border-radius: 6px;
  pointer-events: none;
  transition: border-color 0.3s;
}

.scientific-card::after {
  content: '';
  position: absolute;
  top: -50%; left: -100%;
  width: 40%; height: 200%;
  background: linear-gradient(
    90deg,
    transparent,
    rgba(20, 184, 166, 0.18),
    transparent
  );
  transition: left 0.85s cubic-bezier(0.23, 1, 0.32, 1);
  pointer-events: none;
}

.scientific-card:hover {
  border-color: var(--sci-accent);
  box-shadow: 0 0 0 1px rgba(20, 184, 166, 0.35),
              0 0 30px rgba(20, 184, 166, 0.18),
              0 20px 25px -5px rgb(0 0 0 / 0.25);
  transform: translateY(-2px);
}

.scientific-card:hover::before {
  border-color: rgba(20, 184, 166, 0.4);
}

.scientific-card:hover::after {
  left: 250%;
}

/* DNA helix decorative element - more prominent and animated */
.dna-helix {
  opacity: 0.9;
  pointer-events: none;
  animation: dna-rotate 9s linear infinite;
}
.dna-base {
  animation: dna-breathe 3.5s ease-in-out infinite;
}

/* Pulsing live indicator (sequencing / active job) */
.live-pulse {
  animation: sci-pulse 2.2s cubic-bezier(0.4, 0, 0.6, 1) infinite;
}
@keyframes sci-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.35; }
}

/* Genome coverage / alignment style progress */
.genome-progress {
  background: linear-gradient(90deg, var(--sci-accent), var(--sci-accent-2));
  box-shadow: 0 0 12px rgba(20, 184, 166, 0.4);
  position: relative;
}
.genome-progress::after {
  content: '';
  position: absolute;
  top: 0; left: 0; right: 0; bottom: 0;
  background: repeating-linear-gradient(
    90deg,
    transparent,
    transparent 3px,
    rgba(255,255,255,0.2) 3px,
    rgba(255,255,255,0.2) 5px
  );
}

/* Scientific sidebar */
.sci-nav-button {
  transition: all 0.15s ease;
  border-left: 4px solid transparent;
  font-weight: 500;
  letter-spacing: 0.3px;
}
.sci-nav-button:hover {
  background: #1E2937;
  border-left-color: var(--sci-accent);
  color: white;
}
.sci-nav-button.active {
  background: #0F172A;
  border-left-color: var(--sci-accent);
  color: var(--sci-accent);
  font-weight: 600;
}

/* Epidemiology accent */
.epi-accent { color: var(--sci-epi); }

/* Sequence-like text styling */
.sequence-text {
  font-family: ui-monospace, monospace;
  letter-spacing: 1.5px;
  opacity: 0.7;
}

/* Visible section dividers (high contrast on dark theme) */
.sci-divider {
  height: 1px;
  background: linear-gradient(to right, transparent, #14B8A6, transparent);
  opacity: 0.4;
  margin: 10px 0;
}

/* === NEW ANIMATIONS === */

/* Enhanced pulsing for live processes */
.live-pulse {
  animation: sci-pulse 2.2s cubic-bezier(0.4, 0, 0.6, 1) infinite;
}
@keyframes sci-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.35; }
}

/* Flowing genome coverage progress */
.genome-progress {
  background: linear-gradient(90deg, var(--sci-accent), #5EEAD4, var(--sci-accent));
  background-size: 200% 100%;
  box-shadow: 0 0 12px rgba(20, 184, 166, 0.5);
  animation: genome-flow 2.8s linear infinite;
}
@keyframes genome-flow {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

/* Rotating DNA helix */
.dna-helix {
  animation: dna-rotate 9s linear infinite;
  transform-origin: center;
  opacity: 0.9;
}
@keyframes dna-rotate {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

/* Breathing base pairs on DNA */
.dna-base {
  animation: dna-breathe 3.5s ease-in-out infinite;
}
@keyframes dna-breathe {
  0%, 100% { opacity: 0.6; }
  50% { opacity: 1; }
}

/* Flowing sequence letters */
.sequence-flow {
  font-family: ui-monospace, monospace;
  letter-spacing: 3.5px;
  background: linear-gradient(90deg, #14B8A6, #5EEAD4, #14B8A6);
  background-size: 200% 100%;
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  animation: sequence-flow 3.2s linear infinite;
}
@keyframes sequence-flow {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

/* Card entrance with subtle lift */
.scientific-card {
  animation: card-enter 0.45s cubic-bezier(0.23, 1, 0.32, 1);
}
@keyframes card-enter {
  from {
    opacity: 0;
    transform: translateY(10px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

/* Subtle breathing on status indicators */
.breathe {
  animation: breathe 4.5s ease-in-out infinite;
}
@keyframes breathe {
  0%, 100% { opacity: 0.8; }
  50% { opacity: 1; }
}

/* High-class holographic header */
header {
  background: rgba(5, 7, 15, 0.92) !important;
  border-bottom: 1px solid rgba(20, 184, 166, 0.12) !important;
  box-shadow: 0 8px 32px -12px rgba(0, 0, 0, 0.8),
              0 0 0 1px rgba(20, 184, 166, 0.06) inset;
  backdrop-filter: blur(20px);
  position: relative;
  z-index: 20;
}

header::after {
  content: '';
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  height: 1px;
  background: linear-gradient(
    to right,
    transparent 10%,
    #14B8A6 30%,
    #5EEAD4 50%,
    #14B8A6 70%,
    transparent 90%
  );
  opacity: 0.35;
}

/* Futuristic sidebar glass panel */
.sci-sidebar {
  background: rgba(5, 7, 15, 0.75);
  border-right: 1px solid rgba(20, 184, 166, 0.08);
  backdrop-filter: blur(16px);
}

/* === Form controls — high contrast on dark scientific theme === */
.q-field, .q-input, .q-select {
  color: var(--sci-text);
}

.q-field__label {
  color: var(--sci-text) !important;
  opacity: 0.85;
  font-weight: 500;
}

.q-field__native,
.q-field__input,
.q-select .q-field__native {
  color: var(--sci-text) !important;
}

.q-field__control {
  background: var(--sci-surface-2) !important;
  border-color: var(--sci-surface-2) !important;
  border-radius: 4px;
}

.q-field__control:hover,
.q-field__control:focus-within {
  border-color: var(--sci-accent) !important;
}

.q-field__append {
  color: var(--sci-muted);
}

/* Placeholder text */
.q-placeholder, input::placeholder {
  color: #64748B !important;
  opacity: 0.75;
}

/* === Dark dropdown menu for Quasar selects (fixes invisible light text on white bg) === */
.q-menu,
.q-select .q-menu,
.q-menu.q-position-engine,
.q-list {
  background: var(--sci-surface) !important;
  color: var(--sci-text) !important;
  border: 1px solid var(--sci-surface-2) !important;
  border-radius: 6px !important;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5) !important;
}

.q-item,
.q-item__label,
.q-item__section,
.q-item__label span {
  color: var(--sci-text) !important;
  background-color: transparent !important;
}

.q-item {
  padding: 8px 14px !important;
  min-height: 36px;
}

.q-item:hover,
.q-item.q-hover {
  background: var(--sci-surface-2) !important;
  color: var(--sci-text) !important;
}

.q-item.q-selected,
.q-item--active,
.q-item[aria-selected="true"] {
  background: var(--sci-accent) !important;
  color: #02040A !important;
  font-weight: 600;
}

.q-item.q-selected .q-item__label,
.q-item--active .q-item__label {
  color: #02040A !important;
}

/* Make sure the displayed value in the closed select is visible */
.q-select .q-field__native,
.q-select .q-field__input {
  color: var(--sci-text) !important;
}

/* Improve focus ring on select */
.q-field--focused .q-field__control {
  border-color: var(--sci-accent) !important;
  box-shadow: 0 0 0 1px rgba(20, 184, 166, 0.3) !important;
}

/* Reduced motion - best practice accessibility */
@media (prefers-reduced-motion: reduce) {
  .scientific-bg,
  .scientific-bg *,
  .dna-helix-layer,
  .data-streams,
  .bg-effects-layer {
    animation: none !important;
    transition: none !important;
  }
}

/* Extra premium touches */
.bg-effects-layer {
  mix-blend-mode: normal;
}
</style>

<!-- Mouse parallax + beautiful lightweight particle system (best practice: canvas + requestAnimationFrame) -->
<script>
(function() {
  const bg = document.querySelector('.scientific-bg');
  if (!bg) return;

  // Mouse parallax via CSS custom properties (very smooth)
  function updateMouse(e) {
    const rect = bg.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * 100;
    const y = ((e.clientY - rect.top) / rect.height) * 100;
    bg.style.setProperty('--mouse-x', x);
    bg.style.setProperty('--mouse-y', y);
  }
  bg.addEventListener('mousemove', updateMouse, { passive: true });

  // Elegant floating particles (genomic constellation / data points)
  const canvas = document.getElementById('bg-particles');
  if (!canvas) return;

  const ctx = canvas.getContext('2d', { alpha: true });
  let w = 0, h = 0;
  let particles = [];

  function resize() {
    const rect = bg.getBoundingClientRect();
    w = canvas.width = Math.floor(rect.width);
    h = canvas.height = Math.floor(rect.height);
  }

  function createParticles(count) {
    particles = [];
    for (let i = 0; i < count; i++) {
      particles.push({
        x: Math.random() * w,
        y: Math.random() * h,
        vx: (Math.random() - 0.5) * 0.18,
        vy: (Math.random() - 0.5) * 0.18,
        size: Math.random() * 1.8 + 0.6,
        alpha: Math.random() * 0.55 + 0.25,
        hue: Math.random() > 0.7 ? 174 : 165   // teal range
      });
    }
  }

  function draw() {
    ctx.clearRect(0, 0, w, h);

    // Very subtle connections (constellation effect)
    ctx.strokeStyle = 'rgba(20,184,166,0.07)';
    ctx.lineWidth = 0.6;

    for (let i = 0; i < particles.length; i++) {
      for (let j = i + 1; j < particles.length; j++) {
        const dx = particles[i].x - particles[j].x;
        const dy = particles[i].y - particles[j].y;
        const dist = Math.sqrt(dx*dx + dy*dy);
        if (dist < 110) {
          ctx.globalAlpha = (1 - dist / 110) * 0.35;
          ctx.beginPath();
          ctx.moveTo(particles[i].x, particles[i].y);
          ctx.lineTo(particles[j].x, particles[j].y);
          ctx.stroke();
        }
      }
    }
    ctx.globalAlpha = 1;

    // Draw particles
    for (const p of particles) {
      ctx.fillStyle = `hsla(${p.hue}, 85%, 72%, ${p.alpha})`;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
      ctx.fill();

      // gentle glow
      ctx.fillStyle = `hsla(${p.hue}, 90%, 82%, ${p.alpha * 0.25})`;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.size * 2.2, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function update() {
    const mx = (parseFloat(bg.style.getPropertyValue('--mouse-x')) || 50) / 100 * w;
    const my = (parseFloat(bg.style.getPropertyValue('--mouse-y')) || 50) / 100 * h;

    for (const p of particles) {
      p.x += p.vx;
      p.y += p.vy;

      // Gentle attraction to mouse (very subtle)
      const dx = mx - p.x;
      const dy = my - p.y;
      const dist = Math.sqrt(dx*dx + dy*dy) || 1;
      if (dist < 260) {
        p.vx += (dx / dist) * 0.0035;
        p.vy += (dy / dist) * 0.0035;
      }

      // soft bounce
      if (p.x < 0 || p.x > w) p.vx *= -1;
      if (p.y < 0 || p.y > h) p.vy *= -1;

      // gentle speed limit
      const speed = Math.sqrt(p.vx*p.vx + p.vy*p.vy);
      if (speed > 0.32) {
        p.vx = (p.vx / speed) * 0.31;
        p.vy = (p.vy / speed) * 0.31;
      }
    }
  }

  let raf;
  function loop() {
    update();
    draw();
    raf = requestAnimationFrame(loop);
  }

  function start() {
    resize();
    createParticles(28); // low count = premium, not noisy
    loop();

    window.addEventListener('resize', () => {
      resize();
      createParticles(28);
    }, { passive: true });

    // Pause when tab hidden (good practice)
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) cancelAnimationFrame(raf);
      else loop();
    });
  }

  // Start after DOM ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
</script>
''', shared=True)

# -----------------------------------------------------------------------------
# State
# -----------------------------------------------------------------------------
state = {
    "platform": get_platform_info(),
    "venv": detect_venv(),
    "logs": [],
    "current_section": "home",
}

content_container = None  # Will be set in main_page

def log(msg: str):
    """Append to logs. Actual UI update happens via timer (thread-safe)."""
    ts = datetime.now().strftime("%H:%M:%S")
    state["logs"].append(f"[{ts}] {msg}")


def refresh_log_panel():
    """Safely refresh the global log panel from the main thread only."""
    global log_panel
    if 'log_panel' in globals() and log_panel:
        try:
            log_panel.set_content("<br>".join(state["logs"][-15:]))
        except Exception:
            # Element was deleted during re-render (set_content etc.). Will be recreated.
            pass


# -----------------------------------------------------------------------------
# UI Helpers
# -----------------------------------------------------------------------------
def set_content(builder, section_key: str | None = None):
    """Replace the main content area cleanly.
    Protected against 'client deleted' errors that can occur after refreshes,
    background updates, or client lifecycle events in NiceGUI.
    """
    if section_key:
        state["current_section"] = section_key
    try:
        if content_container is None:
            return
        content_container.clear()
        with content_container:
            builder()
        # Refresh sidebar to update active state after navigation
        try:
            sidebar_navigation.refresh()
        except Exception:
            pass
    except RuntimeError as e:
        if "client this element belongs to has been deleted" in str(e):
            # This can happen on rapid navigation, page refresh, or after heavy background work.
            # The UI will be in a consistent state on next interaction or reload.
            try:
                ui.notify("UI was reset. Click a menu item again or reload the page.", type="warning")
            except Exception:
                pass
        else:
            raise


def header():
    with ui.header().classes("items-center justify-between q-pa-sm bg-[#0B1120] text-white border-b border-[#14B8A6]/30"):
        # Animated DNA helix + title
        with ui.row().classes("items-center gap-3"):
            ui.html('''
                <svg width="34" height="34" viewBox="0 0 34 34" class="dna-helix">
                    <defs>
                        <linearGradient id="dnaGrad" x1="0%" y1="0%" x2="0%" y2="100%">
                            <stop offset="0%" stop-color="#14B8A6"/>
                            <stop offset="50%" stop-color="#5EEAD4"/>
                            <stop offset="100%" stop-color="#14B8A6"/>
                        </linearGradient>
                    </defs>
                    <!-- Left strand -->
                    <path d="M9 5 Q 5 9, 9 13 Q 13 17, 9 21 Q 5 25, 9 29" 
                          fill="none" stroke="url(#dnaGrad)" stroke-width="2.8" stroke-linecap="round"/>
                    <!-- Right strand -->
                    <path d="M25 5 Q 29 9, 25 13 Q 21 17, 25 21 Q 29 25, 25 29" 
                          fill="none" stroke="url(#dnaGrad)" stroke-width="2.8" stroke-linecap="round"/>
                    <!-- Base pairs with breathing -->
                    <line x1="9" y1="7" x2="25" y2="7" stroke="#5EEAD4" stroke-width="1.8" class="dna-base"/>
                    <line x1="9" y1="13" x2="25" y2="13" stroke="#5EEAD4" stroke-width="1.8" class="dna-base"/>
                    <line x1="9" y1="19" x2="25" y2="19" stroke="#5EEAD4" stroke-width="1.8" class="dna-base"/>
                    <line x1="9" y1="25" x2="25" y2="25" stroke="#5EEAD4" stroke-width="1.8" class="dna-base"/>
                </svg>
            ''')
            with ui.column().classes("gap-0"):
                ui.label("Genomic Profiler").classes("text-xl font-semibold tracking-[-0.5px]")
                ui.label("cgMLST • Phylogenetics • Epidemiology").classes("text-[10px] text-[#14B8A6] tracking-[1.5px] -mt-1")

        with ui.row().classes("items-center gap-2 text-xs"):
            ui.html('<span class="px-2.5 py-px rounded-full bg-[#14B8A6]/10 text-[#14B8A6] border border-[#14B8A6]/20">RESEARCH BUILD</span>')
            ui.label("Microbiology • Genetics • Outbreak Analysis").classes("text-[#64748B] hidden md:block")


@ui.refreshable
def sidebar_navigation():
    """Scientific sidebar — microbiology / genomics aesthetic."""
    with ui.column().classes("w-64 sci-sidebar q-pa-md border-r scientific-bg"):
        ui.label("WORKFLOW").classes("text-[10px] tracking-[2px] text-[#64748B] font-mono mb-1")
        ui.separator().classes("border-[#334155]")

        sections = [
            ("home", "Главная", "🧬"),
            ("env", "Окружение", "🔬"),
            ("tools", "Инструменты", "🧪"),
            ("schema", "Подготовка схемы", "🧬"),
            ("accounts", "Google-аккаунты", "🌍"),
            ("jobs", "Запуск анализа", "🚀"),
            ("results", "Результаты", "📊"),
        ]

        for key, label, icon in sections:
            def make_handler(k=key):
                def handler():
                    state["current_section"] = k
                    set_content(lambda: render_section(k), section_key=k)
                    sidebar_navigation.refresh()  # update active highlight
                return handler

            is_active = state.get("current_section") == key
            btn_classes = "w-full justify-start q-my-xs sci-nav-button text-left"
            if is_active:
                btn_classes += " active"

            with ui.button(on_click=make_handler()).props("flat").classes(btn_classes):
                ui.html(f'<span class="text-lg mr-2">{icon}</span>')
                ui.label(label).classes("text-sm")

        ui.separator().classes("border-[#334155] q-my-md")
        ui.button("⟳ Обновить статус", on_click=refresh_status).props("outline size=sm").classes("w-full text-xs")


def render_log_panel():
    global log_panel
    with ui.card().classes("scientific-card w-full q-mt-md"):
        with ui.row().classes("items-center justify-between"):
            ui.label("SEQUENCING LOG").classes("text-[10px] tracking-[2px] text-[#64748B] font-mono")
            ui.html('<span class="live-pulse text-[#14B8A6] text-xs">● LIVE</span>')
        log_panel = ui.html("<br>".join(state["logs"][-12:]) or '<span class="text-[#64748B]">No activity yet. Operations will appear here.</span>').classes("text-xs font-mono bg-[#0F172A] p-3 rounded mt-1 leading-tight")


# -----------------------------------------------------------------------------
# Section Renderers
# -----------------------------------------------------------------------------
def render_home():
    with ui.card().classes("scientific-card q-mb-md"):
        ui.markdown("""
        ### Добро пожаловать в **Genomic Profiler**

        Инструмент для высокоточного **cgMLST**-типирования патогенов.<br>
        Разработан для эпидемиологов, микробиологов и генетиков.
        """)

    with ui.row().classes("gap-4"):
        with ui.card().classes("scientific-card flex-1"):
            ui.label("ТЕКУЩИЙ СТАТУС").classes("text-[10px] tracking-[2px] text-[#64748B] font-mono")
            plat = state["platform"]
            ui.label(f"WSL: {'✓' if plat['in_wsl'] else '✗'}   •   Python {plat['python']}")

        with ui.card().classes("scientific-card flex-1"):
            ui.label("ГОТОВНОСТЬ ПАЙПЛАЙНА").classes("text-[10px] tracking-[2px] text-[#64748B] font-mono")
            venv_ready = venv_manager.venv_exists()
            tstatus = tool_installer.get_all_status()
            missing = [t for t, i in tstatus.items() if not i["found"]]

            status = []
            if venv_ready: status.append("Venv ✓")
            if not missing: status.append("Tools ✓")
            ui.label("  •  ".join(status) or "Требуется подготовка")

    ui.markdown("""
    **Рабочий процесс**  
    Подготовка окружения → Инструменты → Схема → Параллельные запуски → Объединение

    <span class="text-[#14B8A6]">Визуализация генетических расстояний • Эпидемических кластеров • Филогений</span>
    """).classes("text-sm mt-4")

    # Animated sequence flow decoration
    ui.html('''
        <div class="sequence-flow text-[11px] mt-5 tracking-[4px] select-none">
            ATGC - GCTA - CGAT - TACG - ATGC - GCTA - ATGC
        </div>
    ''')


def render_environment():
    ui.label("1. Окружение и виртуальная среда").classes("text-h4 q-mb-md")

    ui.markdown("""
    **Важно для Windows пользователей:**  
    Запускайте этот GUI внутри WSL. Рекомендуемое виртуальное окружение — `.venv_wsl`.
    """)

    with ui.card().classes("scientific-card"):
        ui.markdown("**Состояние окружения**")
        plat = state["platform"]
        ui.label(f"Система: {plat['system']} ({plat['machine']})")
        ui.label(f"Python: {plat['python']}")
        ui.label(f"Работаем в WSL: {'Да ✓' if plat['in_wsl'] else 'Нет (рекомендуется WSL)'}")

    with ui.card().classes("scientific-card q-mt-md"):
        ui.markdown("**Виртуальное окружение**")
        exists = venv_manager.venv_exists()
        if exists:
            ui.label(f"✓ Виртуальное окружение найдено: {venv_manager.venv_path}").classes("text-positive")
        else:
            ui.label("Виртуальное окружение не найдено").classes("text-warning")

        installed = venv_manager.get_installed_packages() if exists else []
        ui.label(f"Установлено пакетов: {len(installed)}")

        def run_create():
            def progress(msg):
                log(msg)

            state = {"done": False, "success": None, "msg": ""}

            def poll():
                if state["done"]:
                    t.cancel()
                    if state["success"]:
                        ui.notify(state["msg"], type="positive")
                    else:
                        ui.notify(state["msg"], type="negative")
                    log(state["msg"])
                    refresh_log_panel()
                    set_content(lambda: render_section("env"))

            t = ui.timer(0.2, poll)

            def do_create():
                success, msg = venv_manager.create_venv(progress_callback=progress)
                state["done"] = True
                state["success"] = success
                state["msg"] = msg

            threading.Thread(target=do_create, daemon=True).start()

        ui.button("Создать виртуальное окружение", on_click=run_create).props("color=primary")

        def run_install_deps():
            def progress(msg):
                log(msg)

            state = {"done": False, "success": None, "msg": ""}

            def poll():
                if state["done"]:
                    t.cancel()
                    if state["success"]:
                        ui.notify(state["msg"], type="positive")
                    else:
                        ui.notify(state["msg"], type="negative")
                    log(state["msg"])
                    refresh_log_panel()
                    set_content(lambda: render_section("env"))

            t = ui.timer(0.2, poll)

            def do_install():
                success, msg = venv_manager.install_packages(progress_callback=progress)
                state["done"] = True
                state["success"] = success
                state["msg"] = msg

            threading.Thread(target=do_install, daemon=True).start()

        ui.button("Установить все необходимые пакеты", on_click=run_install_deps).props("outline")

        ui.markdown(f"""
        **Основные пакеты, которые будут установлены:**
        {', '.join(REQUIRED_PACKAGES[:6])}...
        """)


def render_tools():
    ui.label("2. Установка внешних инструментов (lexicmap + blastn)").classes("text-h4 q-mb-md text-[#E0F2FE]")

    ui.markdown("Эти бинарники необходимы для работы пайплайна. GUI может скачать их автоматически под вашу платформу.")

    status = tool_installer.get_all_status()
    plat = tool_installer.get_platform_key()

    with ui.card().classes("scientific-card"):
        ui.label(f"PLATFORM: {plat.upper()}").classes("text-[10px] tracking-[2px] text-[#64748B] font-mono")

        for tool_name in ["lexicmap", "blastn"]:
            info = status.get(tool_name, {})
            with ui.row().classes("items-center q-my-sm"):
                ui.label(f"▸ {tool_name}").classes("w-28 font-mono text-sm")
                if info.get("found"):
                    version = info.get("version") or "installed"
                    ui.label(f"✓ {version}").classes("text-[#10B981] font-mono")
                else:
                    ui.label("MISSING").classes("text-[#F97316] breathe")

                ui.button("INSTALL", on_click=lambda t=tool_name: install_tool_action(t)).props("size=sm color=teal outline")

    with ui.row():
        ui.button("Установить все недостающие", on_click=install_all_missing_tools).props("color=primary")
        ui.button("Обновить статус", on_click=lambda: set_content(lambda: render_section("tools"))).props("outline")

    # Manual install section - wrapped in card for proper surface contrast
    with ui.card().classes("scientific-card q-mt-md q-pa-md"):
        ui.label("Ручная установка (если авто не сработало)").classes("text-[#E0F2FE] text-bold mb-2")

        manual_tool = ui.select(["lexicmap", "blastn"], label="Инструмент", value="lexicmap").props("color=teal outlined dense")
        manual_path = ui.input(
            label="Путь к существующему бинарнику",
            placeholder="/path/to/lexicmap или C:\\tools\\lexicmap.exe"
        ).props("color=teal")

        def manual_install():
            if not manual_path.value:
                ui.notify("Укажите путь к файлу", type="warning")
                return
            src = Path(manual_path.value.strip())
            success, msg = tool_installer.install_from_path(manual_tool.value, src)
            if success:
                ui.notify(msg, type="positive")
                log(msg)
            else:
                ui.notify(msg, type="negative")
                log(f"Manual install failed: {msg}")
            refresh_log_panel()
            set_content(lambda: render_section("tools"))

        ui.button("Использовать указанный файл", on_click=manual_install).props("outline color=teal")

        ui.html('<div class="text-[#64748B] text-xs mt-3">'
                'Укажите полный путь к уже скачанному бинарнику (lexicmap или blastn). '
                'GUI скопирует его во внутреннюю папку tools/.</div>')


def render_schema():
    ui.label("3. Подготовка схемы и референсов").classes("text-h4 q-mb-md")

    ui.markdown("""
    Выберите схему. GUI запустит подготовку (скачивание с cgmlst.org + Pass1 reference + LMDB).<br>
    <span class="text-[#14B8A6]/70 text-xs">Схемы из публичной базы cgMLST.org - 40+ патогенов</span>
    """)

    # Animated sequence decoration in schema section
    ui.html('''
        <div class="sequence-flow text-xs mt-2 opacity-40 tracking-[3px]">
            A T G C — G C T A — C G A T
        </div>
    ''')

    # Small "genome assembly" animation concept
    ui.html('''
      <div style="margin-top: 8px; font-size: 10px; color: #64748B; font-family: monospace;">
        GENOME ASSEMBLY
        <div style="height: 3px; background: #334155; margin-top: 2px; position: relative; overflow: hidden;">
          <div style="position: absolute; height: 100%; width: 30%; background: linear-gradient(90deg, #14B8A6, #5EEAD4); animation: assembly-slide 2.2s linear infinite;"></div>
        </div>
      </div>
      <style>
        @keyframes assembly-slide {
          0% { left: -30%; }
          100% { left: 100%; }
        }
      </style>
    ''')

    schema_choices = schema_prep.get_schema_choices()
    default_key = "Ecoli" if "Ecoli" in schema_choices else list(schema_choices.keys())[0]
    selected_schema = ui.select(schema_choices, label="Схема", value=default_key).props("color=teal outlined dense")

    # Checkbox defined early so nested functions can safely close over it
    force_cb = ui.checkbox("Force re-download / rebuild (очистить перед запуском)", value=False).props("dense")

    def refresh_list():
        schema_prep.refresh_schema_list()
        ui.notify("Список схем обновлён с сайта")
        set_content(lambda: render_section("schema"))

    def do_prepare():
        key = selected_schema.value
        do_force = force_cb.value

        def progress(msg):
            log(msg)

        state = {"done": False, "success": None, "msg": ""}

        def poll():
            if state["done"]:
                t.cancel()
                if state["success"]:
                    ui.notify(state["msg"], type="positive")
                else:
                    ui.notify(state["msg"], type="negative")
                log(state["msg"])
                refresh_log_panel()
                # Use render_section so that the log_panel is properly re-attached
                set_content(lambda: render_section("schema"))

        t = ui.timer(0.2, poll)

        if do_force:
            # Immediately remove old manifest so status doesn't claim "prepared" based on stale data
            # while we are re-building fastas + LMDBs
            try:
                if schema_prep.manifest_path.exists():
                    schema_prep.manifest_path.unlink()
            except Exception:
                pass

        def background_prepare():
            success, msg = schema_prep.prepare_schema(
                key,
                progress_callback=progress,
                force=do_force,
            )
            state["done"] = True
            state["success"] = success
            state["msg"] = msg

        threading.Thread(target=background_prepare, daemon=True).start()

        # Force a re-render shortly after click so the status area reflects the start of preparation
        ui.timer(0.15, lambda: set_content(lambda: render_section("schema")), once=True)

    with ui.row().classes("items-center gap-2"):
        ui.button("Подготовить схему", on_click=do_prepare).props("color=primary")
        ui.button("Обновить список с сайта", on_click=refresh_list).props("outline size=sm")

    # Rich status based on new prepare_cgmlst layout (alleles + LMDB + manifest + pass1)
    # Always show current on-disk counts. Only claim "fully prepared" when is_prepared() is strict.
    status = schema_prep.get_status(selected_schema.value)
    fasta_c = status.get("fasta_count", 0)
    lmdb_c = status.get("lmdb_count", 0)

    if status["prepared"]:
        ui.label(f"✓ Подготовлено: {fasta_c} локусов, {lmdb_c} LMDB").classes("text-positive")
        if status.get("manifest"):
            ui.label(f"Манифест: {status['manifest'].get('schema_name', '?')} (создан {status['manifest'].get('created_utc', '')[:10]})").classes("text-[10px] text-[#64748B]")
    else:
        ui.label(f"Текущие файлы: {fasta_c} локусов, {lmdb_c} LMDB — схема не полностью готова").classes("text-warning")

    ui.label(f"Доступно схем: {len(schema_choices) - 1} (плюс custom)").classes("text-caption text-grey-6")

    ui.markdown("""
    Подготовка использует актуальную архитектуру prepare_cgmlst.py:<br>
    <b>1.</b> schema (скачивание аллелей + ref_loci.csv) → <b>2.</b> pass1 (локальный референс) → <b>3.</b> build-lmdb<br>
    Это может занять много времени. Следите за логами.
    """)


# -----------------------------------------------------------------------------
# Google Accounts — the part we are actively improving
# -----------------------------------------------------------------------------
def render_accounts():
    ui.label("4. Google-аккаунты для параллельных запусков").classes("text-h4 q-mb-md")

    ui.markdown("""
    Добавляйте несколько аккаунтов, чтобы запускать большие коллекции геномов параллельно.
    Каждый аккаунт получает свою изолированную конфигурацию.
    """)

    accounts = account_manager.list_accounts()

    if accounts:
        for acc in accounts:
            with ui.card().classes("q-my-sm"):
                ui.label(f"**{acc.name}**").classes("text-bold")
                ui.label(f"ID: {acc.id}  |  Статус: {acc.status}")
                ui.label(f"Config: {acc.config_path}")
                ui.button("Проверить", size="sm", on_click=lambda a=acc: check_account(a))
                ui.button("Удалить", size="sm", on_click=lambda a=acc: delete_account(a)).props("color=negative outline")
    else:
        ui.label("У вас пока нет добавленных аккаунтов.").classes("text-grey-6 q-my-md")

    ui.button("Добавить новый Google-аккаунт", on_click=open_auth_dialog).props("color=primary q-mt-lg")


def check_account(acc: AccountProfile):
    ui.notify(f"Проверка аккаунта {acc.name}...")
    # In future: run `colab sessions --config ...`
    account_manager.update_status(acc.id, "valid")
    ui.notify("Статус обновлён (демо)")
    set_content(render_accounts)


def delete_account(acc: AccountProfile):
    if account_manager.remove_account(acc.id):
        ui.notify(f"Аккаунт {acc.name} удалён")
        set_content(render_accounts)


def open_auth_dialog():
    with ui.dialog() as dialog, ui.card().classes("w-[620px]"):
        ui.label("Добавление нового Google-аккаунта").classes("text-h6 q-mb-sm")

        name_input = ui.input("Понятное имя", value="Аккаунт лаборатории").classes("w-full")

        ui.markdown("**Шаг 1: Авторизация**")
        ui.label("Нажмите кнопку. Откроется браузер для входа в Google.")

        url_display = ui.input("").props("readonly").classes("w-full q-mt-sm").style("display: none")

        def start_oauth():
            # TODO: replace with real call to colab --auth oauth2 using isolated config
            auth_url = "https://accounts.google.com/o/oauth2/v2/auth?scope=https://www.googleapis.com/auth/drive&response_type=code&..."  # placeholder
            try:
                if is_wsl():
                    subprocess.Popen(["cmd.exe", "/c", "start", "", auth_url])
                else:
                    webbrowser.open(auth_url, new=2)
            except Exception as e:
                ui.notify(f"Не удалось автоматически открыть браузер: {e}", type="warning")

            url_display.style("display: block")
            url_display.value = auth_url
            log(f"Открыта ссылка авторизации для {name_input.value}")

        ui.button("Открыть ссылку авторизации в браузере", on_click=start_oauth).props("color=primary")

        ui.markdown("**Шаг 2: Вставьте код**")
        ui.label("После успешной авторизации Google покажет длинный код. Вставьте его сюда.")
        code_input = ui.input("Код подтверждения").classes("w-full").props("autocomplete=off")

        def complete_auth():
            if not code_input.value.strip():
                ui.notify("Пожалуйста, введите код из браузера", type="warning")
                return

            friendly_name = name_input.value.strip() or "Без имени"
            acc = account_manager.add_account(friendly_name)

            # In real version we would feed the code to the colab process here
            account_manager.update_status(acc.id, "valid")

            log(f"Аккаунт успешно добавлен: {friendly_name}")
            ui.notify(f"Аккаунт «{friendly_name}» добавлен!", type="positive")
            dialog.close()
            set_content(render_accounts)

        ui.button("Подтвердить и сохранить аккаунт", on_click=complete_auth).props("color=positive q-mt-md")
        ui.button("Отмена", on_click=dialog.close).props("flat q-ml-sm")


# -----------------------------------------------------------------------------
# Other sections (placeholders for now)
# -----------------------------------------------------------------------------
def render_jobs():
    ui.label("5. Настройка и запуск").classes("text-h4")
    ui.markdown("Выбор списка геномов, параметров запуска и запуск через несколько аккаунтов.")
    ui.button("Запустить анализ", on_click=lambda: ui.notify("Будет вызван colab_cli_launcher.py"))


def render_results():
    ui.label("6. Мониторинг и объединение результатов").classes("text-h4")
    ui.markdown("Сбор архивов с Google Drive и запуск merge_novel_overlays.py. Визуализация MST / филогенетического дерева.")

    # === HOLOGRAPHIC 3D MST (reliable pure CSS/JS - always visible) ===
    with ui.card().classes("scientific-card mt-3"):
        ui.label("✨ HOLOGRAPHIC 3D MST — Minimum Spanning Tree").classes("text-sm font-mono mb-2 text-[#14B8A6]")
        ui.markdown('<span class="text-[10px] text-[#64748B]">Drag to rotate • Auto spin • Glowing 3D depth</span>').classes("mb-1")

        ui.html('''
        <div id="holo-mst-3d" style="
            width:100%; height:340px; 
            background:#05080F;
            border:1px solid #14B8A6; border-radius:10px;
            position:relative; overflow:hidden;
            box-shadow: 0 0 0 1px #14b8a6 inset, 0 0 55px rgba(20,184,166,0.3);
            perspective:900px; cursor:grab;
        ">
            <div id="holo-3d-scene" style="
                position:absolute; left:50%; top:50%;
                width:460px; height:270px;
                transform-style:preserve-3d;
                transform:translate(-50%,-50%) rotateX(16deg) rotateY(-32deg);
            ">
                <!-- Nodes -->
                <div class="h3d-node" style="left:50%;top:12%;background:#5eead4;width:28px;height:28px;box-shadow:0 0 22px #5eead4,0 0 45px #14b8a6;transform:translate(-50%,-50%) translateZ(95px);"></div>
                <div class="h3d-node" style="left:20%;top:36%;background:#14b8a6;width:21px;height:21px;box-shadow:0 0 16px #14b8a6;transform:translate(-50%,-50%) translateZ(38px);"></div>
                <div class="h3d-node" style="left:80%;top:38%;background:#14b8a6;width:21px;height:21px;box-shadow:0 0 16px #14b8a6;transform:translate(-50%,-50%) translateZ(52px);"></div>
                <div class="h3d-node" style="left:6%;top:70%;background:#f97316;width:17px;height:17px;box-shadow:0 0 13px #f97316;transform:translate(-50%,-50%) translateZ(-18px);"></div>
                <div class="h3d-node" style="left:38%;top:74%;background:#f97316;width:17px;height:17px;box-shadow:0 0 13px #f97316;transform:translate(-50%,-50%) translateZ(18px);"></div>
                <div class="h3d-node" style="left:92%;top:68%;background:#f97316;width:17px;height:17px;box-shadow:0 0 13px #f97316;transform:translate(-50%,-50%) translateZ(32px);"></div>
                <div class="h3d-node" style="left:55%;top:82%;background:#f97316;width:17px;height:17px;box-shadow:0 0 13px #f97316;transform:translate(-50%,-50%) translateZ(-42px);"></div>

                <!-- Edges -->
                <div class="h3d-edge" style="left:34%;top:24%;width:30%;transform:rotate(26deg) translateZ(66px);"></div>
                <div class="h3d-edge" style="left:50%;top:25%;width:30%;transform:rotate(-22deg) translateZ(73px);"></div>
                <div class="h3d-edge" style="left:13%;top:53%;width:18%;transform:rotate(38deg) translateZ(10px);"></div>
                <div class="h3d-edge" style="left:29%;top:55%;width:11%;transform:rotate(-15deg) translateZ(55px);"></div>
                <div class="h3d-edge" style="left:68%;top:53%;width:20%;transform:rotate(-28deg) translateZ(42px);"></div>
                <div class="h3d-edge" style="left:73%;top:60%;width:14%;transform:rotate(20deg) translateZ(-12px);"></div>
            </div>

            <div style="position:absolute;inset:0;background:linear-gradient(135deg,rgba(20,184,166,0.08),transparent 35%,transparent 65%,rgba(94,234,212,0.06));pointer-events:none;"></div>
            <div style="position:absolute;top:0;left:0;right:0;height:50%;background:linear-gradient(to bottom,rgba(255,255,255,0.035),transparent);pointer-events:none;"></div>
            <div style="position:absolute;bottom:6px;right:10px;font-size:9px;color:#5eead4;opacity:.55;font-family:monospace;">HOLO 3D • MST</div>
        </div>

        <style>
        #holo-mst-3d .h3d-node { position:absolute; border-radius:50%; border:1px solid rgba(255,255,255,.7); transition:transform .15s; }
        #holo-mst-3d .h3d-edge { position:absolute; height:2px; background:linear-gradient(90deg,transparent,#14b8a6,#5eead4); box-shadow:0 0 8px #14b8a6; opacity:.6; transform-origin:left center; }
        </style>
        ''').classes("w-full")

        # Mouse drag + idle animation (always works)
        ui.html('''
        <script>
        (function(){
            const c = document.getElementById('holo-mst-3d');
            const s = document.getElementById('holo-3d-scene');
            if(!c || !s) return;
            let rx=16, ry=-32, drag=false, lx=0, ly=0;
            function upd(){ s.style.transform = `translate(-50%,-50%) rotateX(${rx}deg) rotateY(${ry}deg)`; }
            c.addEventListener('mousedown', e=>{ drag=true; lx=e.clientX; ly=e.clientY; c.style.cursor='grabbing'; });
            window.addEventListener('mouseup', ()=>{ drag=false; c.style.cursor='grab'; });
            c.addEventListener('mousemove', e=>{
                if(!drag) return;
                ry += (e.clientX-lx)*0.7;
                rx += (e.clientY-ly)*0.55;
                rx = Math.max(-50, Math.min(60, rx));
                upd(); lx=e.clientX; ly=e.clientY;
            });
            setInterval(()=>{ if(!drag){ ry += 0.4; upd(); } }, 70);
            c.addEventListener('mouseenter', ()=>{}); c.addEventListener('mouseleave', ()=>{});
            const ns = c.querySelectorAll('.h3d-node');
            setInterval(()=>{ ns.forEach((n,i)=>{ const sc=1+Math.sin(Date.now()/380+i)*0.09; n.style.transform = n.style.transform.replace(/scale\\([^)]+\\)/,'') + ` scale(${sc})`; }); }, 90);
            upd(); c.style.cursor='grab';
        })();
        </script>
        ''')

    with ui.card().classes("scientific-card mt-3"):
        ui.label("Minimum Spanning Tree (MST) — 2D preview").classes("text-sm font-mono mb-2 text-[#64748B]")

        # Interactive MST (Minimum Spanning Tree) preview
        # Hover on nodes or edges → highlight + tooltip with isolate info (GCA, cluster, dist)
        svg_html = (
            '<svg id="mst-svg" width="100%" height="235" viewBox="0 0 540 235" '
            'style="background:#0F172A;border-radius:4px;border:1px solid #334155;cursor:crosshair;">'
            '<defs>'
            '<filter id="glow" x="-50%" y="-50%" width="200%" height="200%">'
            '<feGaussianBlur in="SourceGraphic" stdDeviation="2.8" result="blur"/>'
            '<feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>'
            '</filter>'
            '</defs>'

            '<!-- Edges (MST backbone) -->'
            '<g class="edge" data-from="Ref" data-to="A1" data-dist="12">'
            '<path d="M270 58 L185 108" stroke="#14B8A6" stroke-width="2.8" stroke-linecap="round"/>'
            '</g>'
            '<g class="edge" data-from="Ref" data-to="B1" data-dist="9">'
            '<path d="M270 58 L355 108" stroke="#14B8A6" stroke-width="2.8" stroke-linecap="round"/>'
            '</g>'
            '<g class="edge" data-from="A1" data-to="A2" data-dist="23">'
            '<path d="M185 108 L118 158" stroke="#14B8A6" stroke-width="2.2" stroke-linecap="round"/>'
            '</g>'
            '<g class="edge" data-from="A1" data-to="A3" data-dist="17">'
            '<path d="M185 108 L252 162" stroke="#14B8A6" stroke-width="2.2" stroke-linecap="round"/>'
            '</g>'
            '<g class="edge" data-from="B1" data-to="B2" data-dist="14">'
            '<path d="M355 108 L418 158" stroke="#14B8A6" stroke-width="2.2" stroke-linecap="round"/>'
            '</g>'
            '<g class="edge" data-from="B1" data-to="B3" data-dist="19">'
            '<path d="M355 108 L288 165" stroke="#14B8A6" stroke-width="2.2" stroke-linecap="round"/>'
            '</g>'

            '<!-- Nodes -->'
            '<g class="node" data-id="Ref" data-name="GCA_000456225.1 (Reference)" data-cluster="Reference" data-dist="-">'
            '<circle cx="270" cy="58" r="7.5" fill="#0F172A" stroke="#5EEAD4" stroke-width="2.2"/>'
            '<circle cx="270" cy="58" r="4" fill="#5EEAD4"/>'
            '<text x="270" y="53" fill="#E0F2FE" font-size="7" text-anchor="middle" font-family="monospace">Ref</text>'
            '</g>'
            '<g class="node" data-id="A1" data-name="GCA_012303465.1" data-cluster="Cluster A" data-dist="12">'
            '<circle cx="185" cy="108" r="6" fill="#0F172A" stroke="#14B8A6" stroke-width="1.8"/>'
            '<circle cx="185" cy="108" r="3" fill="#14B8A6"/>'
            '<text x="185" y="104" fill="#E0F2FE" font-size="6.5" text-anchor="middle" font-family="monospace">A1</text>'
            '</g>'
            '<g class="node" data-id="B1" data-name="GCA_021508515.1" data-cluster="Cluster B" data-dist="9">'
            '<circle cx="355" cy="108" r="6" fill="#0F172A" stroke="#14B8A6" stroke-width="1.8"/>'
            '<circle cx="355" cy="108" r="3" fill="#14B8A6"/>'
            '<text x="355" y="104" fill="#E0F2FE" font-size="6.5" text-anchor="middle" font-family="monospace">B1</text>'
            '</g>'
            '<g class="node" data-id="A2" data-name="GCA_023688125.1" data-cluster="Cluster A" data-dist="23">'
            '<circle cx="118" cy="158" r="5" fill="#0F172A" stroke="#F97316" stroke-width="1.5"/>'
            '<circle cx="118" cy="158" r="2.5" fill="#F97316"/>'
            '<text x="118" y="155" fill="#E0F2FE" font-size="6" text-anchor="middle" font-family="monospace">A2</text>'
            '</g>'
            '<g class="node" data-id="A3" data-name="GCA_030797265.1" data-cluster="Cluster A" data-dist="17">'
            '<circle cx="252" cy="162" r="5" fill="#0F172A" stroke="#F97316" stroke-width="1.5"/>'
            '<circle cx="252" cy="162" r="2.5" fill="#F97316"/>'
            '<text x="252" y="159" fill="#E0F2FE" font-size="6" text-anchor="middle" font-family="monospace">A3</text>'
            '</g>'
            '<g class="node" data-id="B2" data-name="GCA_012677565.1" data-cluster="Cluster B" data-dist="14">'
            '<circle cx="418" cy="158" r="5" fill="#0F172A" stroke="#F97316" stroke-width="1.5"/>'
            '<circle cx="418" cy="158" r="2.5" fill="#F97316"/>'
            '<text x="418" y="155" fill="#E0F2FE" font-size="6" text-anchor="middle" font-family="monospace">B2</text>'
            '</g>'
            '<g class="node" data-id="B3" data-name="GCA_018491065.1" data-cluster="Cluster B" data-dist="19">'
            '<circle cx="288" cy="165" r="5" fill="#0F172A" stroke="#F97316" stroke-width="1.5"/>'
            '<circle cx="288" cy="165" r="2.5" fill="#F97316"/>'
            '<text x="288" y="162" fill="#E0F2FE" font-size="6" text-anchor="middle" font-family="monospace">B3</text>'
            '</g>'

            '<!-- Tooltip container -->'
            '<g id="mst-tip" style="display:none; pointer-events:none;">'
            '<rect x="0" y="0" width="180" height="66" rx="4" fill="#0F172A" stroke="#14B8A6" stroke-width="1" opacity="0.96"/>'
            '<text id="tip1" x="8" y="16" fill="#5EEAD4" font-size="9" font-family="monospace"></text>'
            '<text id="tip2" x="8" y="30" fill="#F97316" font-size="8" font-family="monospace"></text>'
            '<text id="tip3" x="8" y="44" fill="#E0F2FE" font-size="8" font-family="monospace"></text>'
            '<text id="tip4" x="8" y="58" fill="#64748B" font-size="7" font-family="monospace"></text>'
            '</g>'
            '</svg>'

            '<script>'
            '(function(){'
            '  const svgEl = document.getElementById("mst-svg");'
            '  if(!svgEl) return;'
            '  const tip = document.getElementById("mst-tip");'
            '  const t1 = document.getElementById("tip1");'
            '  const t2 = document.getElementById("tip2");'
            '  const t3 = document.getElementById("tip3");'
            '  const t4 = document.getElementById("tip4");'

            '  function show(e, data){'
            '    t1.textContent = data.id ? (data.id + " - " + (data.name || "")) : (data.from + " - " + data.to);'
            '    t2.textContent = data.cluster ? ("Cluster: " + data.cluster) : "MST connection";'
            '    t3.textContent = data.dist ? ("Distance: " + data.dist) : "";'
            '    t4.textContent = data.id ? "Hover to highlight connections" : "Part of minimum spanning tree";'
            '    tip.setAttribute("style","display:block;pointer-events:none;");'
            '    const pt = svgEl.createSVGPoint();'
            '    pt.x = e.clientX; pt.y = e.clientY;'
            '    const m = svgEl.getScreenCTM().inverse();'
            '    const p = pt.matrixTransform(m);'
            '    tip.setAttribute("transform", "translate(" + (p.x + 12) + "," + (p.y - 70) + ")");'
            '  }'
            '  function hide(){ tip.setAttribute("style","display:none;"); }'

            '  svgEl.querySelectorAll(".node").forEach(function(n){'
            '    n.addEventListener("mouseenter", function(ev){'
            '      n.querySelectorAll("circle").forEach(function(c){c.setAttribute("filter","url(#glow)"); c.setAttribute("stroke-width","3.5");});'
            '      show(ev, n.dataset);'
            '    });'
            '    n.addEventListener("mouseleave", function(){'
            '      n.querySelectorAll("circle").forEach(function(c){c.removeAttribute("filter"); c.setAttribute("stroke-width", n.dataset.id==="Ref"?"2.2":"1.8");});'
            '      hide();'
            '    });'
            '  });'

            '  svgEl.querySelectorAll(".edge").forEach(function(e){'
            '    const p = e.querySelector("path");'
            '    e.addEventListener("mouseenter", function(ev){'
            '      if(p){ p.setAttribute("stroke","#5EEAD4"); p.setAttribute("stroke-width","4.5"); p.setAttribute("filter","url(#glow)"); }'
            '      show(ev, e.dataset);'
            '    });'
            '    e.addEventListener("mouseleave", function(){'
            '      if(p){ p.setAttribute("stroke","#14B8A6"); p.setAttribute("stroke-width","2.5"); p.removeAttribute("filter"); }'
            '      hide();'
            '    });'
            '  });'
            '})();'
            '</script>'
        )
        ui.html(svg_html).classes("w-full")

        ui.html('<div class="text-[10px] text-[#64748B] mt-1 font-mono">Hover nodes or edges for details — Teal = MST backbone, Orange = cluster members</div>')
    ui.button("Собрать и объединить", on_click=lambda: ui.notify("Запущен merge (будет реализовано)")).props("color=primary mt-3")


# -----------------------------------------------------------------------------
# Tool installation actions (wired to real ToolInstaller)
# Run heavy work in background thread to avoid "Connection lost"
# -----------------------------------------------------------------------------
def install_tool_action(tool_name: str):
    log(f"Starting installation of {tool_name}...")

    # Thread-safe progress state (updated from background, read from timer)
    progress_state = {
        "msg": "Подготовка...",
        "pct": 0.0,
        "done": False,
        "success": None,
        "message": None,
    }

    progress_dialog = ui.dialog()
    with progress_dialog, ui.card().classes("w-96 scientific-card"):
        ui.label(f"Установка {tool_name}").classes("text-h6 text-[#E0F2FE]")
        progress_label = ui.label("Подготовка...").classes("text-[#E0F2FE]")
        progress_bar = ui.linear_progress(value=0, show_value=False).props("color=teal").classes("genome-progress h-2")

        def poll_progress():
            progress_label.set_text(progress_state["msg"])
            progress_bar.value = progress_state.get("pct", 0)
            if progress_state["done"]:
                timer.cancel()
                progress_dialog.close()
                if progress_state["success"]:
                    ui.notify(progress_state["message"], type="positive")
                    log(f"SUCCESS: {progress_state['message']}")
                else:
                    ui.notify(progress_state["message"], type="negative")
                    log(f"FAILED: {progress_state['message']}")
                refresh_log_panel()
                set_content(lambda: render_section("tools"))

        timer = ui.timer(0.2, poll_progress)

        ui.button("Отмена", on_click=lambda: (timer.cancel(), progress_dialog.close(), set_content(render_tools))).props("flat color=teal")

    progress_dialog.open()

    def background_work():
        """This runs in a separate thread. Only update state, never create UI here."""
        def progress_cb(msg: str):
            progress_state["msg"] = msg
            if "Downloading" in msg and "%" in msg:
                try:
                    pct_str = msg.split("%")[0].split()[-1]
                    progress_state["pct"] = int(float(pct_str)) / 100.0
                except Exception:
                    pass

        try:
            success, message = tool_installer.download_tool(tool_name, progress_callback=progress_cb)
            progress_state["done"] = True
            progress_state["success"] = success
            progress_state["message"] = message
        except Exception as e:
            progress_state["done"] = True
            progress_state["success"] = False
            progress_state["message"] = f"Unexpected error: {e}"

    threading.Thread(target=background_work, daemon=True).start()


def install_all_missing_tools():
    log("Installing all missing tools...")
    ui.notify("Установка всех недостающих инструментов...")

    state = {"done": False, "results": None}

    def poll():
        if state["done"]:
            t.cancel()
            for tool, msg in state["results"].items():
                log(f"{tool}: {msg}")
            ui.notify("Готово. Проверьте статус инструментов.", type="positive")
            set_content(render_tools)

    t = ui.timer(0.2, poll)

    def background_all():
        results = tool_installer.install_all_missing(progress_callback=log)
        state["results"] = results
        state["done"] = True

    threading.Thread(target=background_all, daemon=True).start()


def render_section(section: str):
    state["current_section"] = section
    if section == "home":
        render_home()
    elif section == "env":
        render_environment()
    elif section == "tools":
        render_tools()
    elif section == "schema":
        render_schema()
    elif section == "accounts":
        render_accounts()
    elif section == "jobs":
        render_jobs()
    elif section == "results":
        render_results()
    else:
        render_home()

    # Always show log panel at the bottom of sections
    render_log_panel()


def refresh_status():
    state["platform"] = get_platform_info()
    state["venv"] = detect_venv()
    ui.notify("Статус обновлён")
    set_content(lambda: render_section(state["current_section"]))


# -----------------------------------------------------------------------------
# Main Application
# -----------------------------------------------------------------------------
@ui.page("/")
def main_page():
    global content_container, log_panel

    header()

    with ui.row().classes("w-full h-screen scientific-bg"):
        # Premium layered background effects (best practice: separate low-z layer)
        ui.html('''
            <div class="bg-effects-layer" style="position:absolute;inset:0;z-index:0;pointer-events:none;overflow:hidden;">
                <div class="dna-helix-layer"></div>
                <div class="data-streams"></div>
                <canvas id="bg-particles" style="position:absolute;inset:0;z-index:4;pointer-events:none;opacity:0.55;"></canvas>
            </div>
        ''')

        sidebar_navigation()

        with ui.column().classes("flex-1 q-pa-lg overflow-auto"):
            content_container = ui.column().classes("w-full")
            with content_container:
                render_home()
                render_log_panel()

            # Periodic safe refresh of the log panel (handles updates coming from background threads)
            ui.timer(0.4, refresh_log_panel)


def main():
    ui.run(
        host=NICEGUI_HOST,
        port=NICEGUI_PORT,
        title="cgMLST GUI",
        reload=False,
        show=False,   # do not auto-open browser (gio fails in WSL)
    )


if __name__ == "__main__":
    print("\n=== cgMLST GUI ===")
    print("Open in your Windows browser:")
    print(f"  http://localhost:{NICEGUI_PORT}")
    print(f"  or one of the other IPs shown above")
    print("Do NOT rely on auto-open (it fails in WSL).")
    print("====================\n")
    main()
