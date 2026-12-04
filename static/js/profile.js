/* Профиль: мелкие улучшения раскрывающихся форм.
   - placeholder поля «Контакт» следует за выбранным типом;
   - «Отмена» закрывает ближайший details без перезагрузки;
   - Escape закрывает открытый редактор и возвращает фокус на строку.
   Всё — прогрессивное улучшение: без JS формы и details работают штатно. */
(() => {
  'use strict';

  const all = (root, selector) => Array.from(root.querySelectorAll(selector));

  function placeholderFor(select) {
    const option = select.options[select.selectedIndex];
    return (option && option.getAttribute('data-placeholder')) || '';
  }

  function syncPlaceholder(select) {
    if (!select || select.matches('[data-contact-kind]') === false) return;
    const form = select.closest('form');
    if (!form) return;
    const input = form.querySelector('[data-contact-value]');
    if (!input) return;
    const next = placeholderFor(select);
    if (next && input.getAttribute('placeholder') !== next) {
      input.setAttribute('placeholder', next);
    }
  }

  function initPlaceholders(root) {
    all(root, 'select[data-contact-kind]').forEach((select) => {
      syncPlaceholder(select);
      select.addEventListener('change', () => syncPlaceholder(select));
    });
  }

  function closeDetails(target) {
    const details = target.closest('details');
    if (!details || !details.open) return false;
    details.open = false;
    const summary = details.querySelector('summary');
    if (summary && typeof summary.focus === 'function') {
      summary.focus({ preventScroll: true });
    }
    return true;
  }

  document.addEventListener('click', (event) => {
    if (event.defaultPrevented || event.button !== 0) return;
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const cancel = target.closest('[data-profile-details-close]');
    if (!cancel) return;
    if (closeDetails(cancel)) {
      event.preventDefault();
    }
  });

  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    if (target.matches('select, option')) return;
    const details = target.closest('details[open]');
    if (!details) return;
    if (!details.matches('.profile-contact, .profile-contact-add, .profile-ticket__edit')) return;
    event.preventDefault();
    details.open = false;
    const summary = details.querySelector('summary');
    if (summary && typeof summary.focus === 'function') {
      summary.focus({ preventScroll: true });
    }
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => initPlaceholders(document));
  } else {
    initPlaceholders(document);
  }
})();
