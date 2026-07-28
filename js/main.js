(() => {
  const mobileButton = document.querySelector('#mobile-menu-button');
  const mobileMenu = document.querySelector('#mobile-menu');

  if (mobileButton && mobileMenu) {
    const setMobileMenu = (isOpen) => {
      mobileButton.setAttribute('aria-expanded', String(isOpen));
      mobileButton.setAttribute('aria-label', isOpen ? 'Close navigation' : 'Open navigation');
      mobileButton.textContent = isOpen ? '×' : '☰';
      mobileMenu.classList.toggle('hidden', !isOpen);
    };

    mobileButton.addEventListener('click', () => {
      setMobileMenu(mobileButton.getAttribute('aria-expanded') !== 'true');
    });

    mobileMenu.querySelectorAll('a').forEach((link) => link.addEventListener('click', () => setMobileMenu(false)));
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') setMobileMenu(false);
    });
  }

  const accordionButtons = [...document.querySelectorAll('[data-accordion-group] .accordion-trigger')];
  accordionButtons.forEach((button) => {
    button.addEventListener('click', () => {
      accordionButtons.forEach((candidate) => {
        const panel = document.querySelector(`#${candidate.getAttribute('aria-controls')}`);
        const isCurrent = candidate === button;
        candidate.setAttribute('aria-expanded', String(isCurrent));
        if (panel) panel.classList.toggle('hidden', !isCurrent);
      });
    });
  });

  const form = document.querySelector('#quick-skim-form');
  const websiteInput = document.querySelector('#tripwire-url-input');
  const questionInput = document.querySelector('#tripwire-keyword-input');
  const output = document.querySelector('#terminal-output');
  const state = document.querySelector('#terminal-state');
  const error = document.querySelector('#tripwire-error');
  const submit = document.querySelector('#tripwire-submit');
  const results = document.querySelector('#scan-results');
  const gate = document.querySelector('#scan-gate');

  const appendLine = (text, tone = '') => {
    if (!output) return;
    const line = document.createElement('p');
    line.className = 'terminal-line';
    line.dataset.tone = tone;
    line.textContent = text;
    output.append(line);
    requestAnimationFrame(() => line.classList.add('is-visible'));
  };

  const validWebsite = (value) => {
    try {
      const url = new URL(value);
      return url.protocol === 'https:' || url.protocol === 'http:';
    } catch {
      return false;
    }
  };

  if (form && websiteInput && questionInput && output && state && error && submit && results && gate) {
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      const website = websiteInput.value.trim();
      const question = questionInput.value.trim();

      if (!validWebsite(website) || question.length < 4) {
        error.textContent = 'Add a public website address and specific target keywords to run the AEO Quick Skim demonstration.';
        error.classList.remove('hidden');
        return;
      }

      error.classList.add('hidden');
      output.innerHTML = '';
      results.classList.remove('is-revealed');
      gate.classList.add('is-hidden');
      submit.disabled = true;
      submit.classList.add('cursor-wait', 'opacity-70');
      state.textContent = 'scanning';

      const domain = new URL(website).hostname.replace(/^www\./, '');
      const steps = [
        [`[CONNECTING] Resolving ${domain}`, 'ok'],
        ['[SCHEMA] Checking Schema.org compliance and public source paths', ''],
        ['[SEMANTIC] Analysing paragraph chunking and answer structure', ''],
        [`[KEYWORDS] Mapping “${question}” to extractable answer signals`, ''],
        ['[TRUST] Scanning for LLM trust signals and citation evidence', 'warn']
      ];

      steps.forEach(([text, tone], index) => {
        window.setTimeout(() => appendLine(text, tone), index * 680);
      });

      window.setTimeout(() => {
        appendLine('Preview complete. The full AEO Visibility Audit PDF requires a live diagnostic connection.', 'ok');
        results.classList.add('is-revealed');
        gate.classList.remove('is-hidden');
        state.textContent = 'preview complete';
        submit.disabled = false;
        submit.classList.remove('cursor-wait', 'opacity-70');
      }, steps.length * 680 + 260);
    });
  }
})();
