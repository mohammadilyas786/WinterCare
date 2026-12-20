/* WinterCare interactive UI utilities: theme toggle, nav drawer, toasts, multi-step wizard, Lucide init */
(function () {
  'use strict';

  const THEME_KEY = 'wintercare-theme';

  function getTheme() {
    return localStorage.getItem(THEME_KEY) || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem(THEME_KEY, theme);
    const btn = document.getElementById('theme-toggle');
    if (btn) {
      btn.setAttribute('aria-label', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
      btn.innerHTML = theme === 'dark'
        ? '<i data-lucide="sun" class="icon"></i>'
        : '<i data-lucide="moon" class="icon"></i>';
    }
    if (window.lucide) window.lucide.createIcons();
    window.dispatchEvent(new CustomEvent('wintercare:theme-changed', { detail: { theme } }));
  }

  window.wcToast = function (message, kind) {
    let wrap = document.getElementById('toast-container');
    if (!wrap) {
      wrap = document.createElement('div');
      wrap.id = 'toast-container';
      wrap.className = 'toast-container';
      document.body.appendChild(wrap);
    }
    const el = document.createElement('div');
    el.className = 'toast ' + (kind || 'success');
    el.setAttribute('role', 'status');
    el.textContent = message;
    wrap.appendChild(el);
    setTimeout(() => {
      el.style.opacity = '0';
      el.style.transition = 'opacity 0.25s ease';
      setTimeout(() => el.remove(), 260);
    }, 4500);
  };

  function initMultiStepForm() {
    const form = document.querySelector('[data-wizard]');
    if (!form) return;

    const panes = Array.from(form.querySelectorAll('.wizard-pane'));
    const tabs = Array.from(document.querySelectorAll('.step-tab'));
    let current = 0;

    function showStep(idx) {
      current = Math.max(0, Math.min(idx, panes.length - 1));
      panes.forEach((p, i) => p.classList.toggle('active', i === current));
      tabs.forEach((t, i) => {
        t.classList.toggle('active', i === current);
        t.classList.toggle('done', i < current);
      });
      if (current === panes.length - 1) updateReviewSummary(form);
    }

    function validateCurrentPane() {
      const inputs = panes[current].querySelectorAll('input, select, textarea');
      for (const el of inputs) {
        if (!el.checkValidity()) {
          el.reportValidity();
          return false;
        }
      }
      return true;
    }

    function updateReviewSummary(f) {
      f.querySelectorAll('[data-review]').forEach((target) => {
        const name = target.getAttribute('data-review');
        const input = f.querySelector(`[name="${name}"]`);
        let val = '';
        if (input) {
          if (input.type === 'radio') {
            const checked = f.querySelector(`[name="${name}"]:checked`);
            val = checked ? checked.value : '';
          } else {
            val = input.value;
          }
        }
        target.textContent = val || '—';
      });
    }

    form.querySelectorAll('[data-next]').forEach((btn) => {
      btn.addEventListener('click', () => {
        if (validateCurrentPane()) showStep(current + 1);
      });
    });
    form.querySelectorAll('[data-prev]').forEach((btn) => {
      btn.addEventListener('click', () => showStep(current - 1));
    });
    tabs.forEach((tab, i) => {
      tab.addEventListener('click', () => {
        if (i <= current || validateCurrentPane()) showStep(i);
      });
    });

    // Prevent double-submit click spam
    form.addEventListener('submit', () => {
      const btn = form.querySelector('button[type="submit"]');
      if (btn) {
        btn.disabled = true;
        btn.textContent = 'Submitting...';
      }
    });

    showStep(0);
  }

  function initSelectAllMatches() {
    const master = document.getElementById('select-all-pairs');
    if (!master) return;
    master.addEventListener('change', () => {
      document.querySelectorAll('.pair-checkbox').forEach((cb) => {
        cb.checked = master.checked;
      });
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    const themeBtn = document.getElementById('theme-toggle');
    if (themeBtn) {
      applyTheme(getTheme());
      themeBtn.addEventListener('click', () => {
        const next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
        applyTheme(next);
      });
    } else if (window.lucide) {
      window.lucide.createIcons();
    }

    const mob = document.getElementById('mobile-menu-btn');
    const nav = document.getElementById('primary-nav');
    if (mob && nav) {
      mob.addEventListener('click', () => {
        const open = nav.classList.toggle('open');
        mob.setAttribute('aria-expanded', String(open));
      });
    }

    // Surface server flash messages as subtle toasts too
    document.querySelectorAll('[data-toast-msg]').forEach((el) => {
      window.wcToast(el.getAttribute('data-toast-msg'), el.getAttribute('data-toast-kind'));
    });

    initMultiStepForm();
    initSelectAllMatches();
  });
})();
