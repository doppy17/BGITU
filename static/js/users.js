/* Фильтры раздела «Пользователи»: <details> ведут себя как один выпадающий
   список. Клик вне открытой панели, открытие другой панели и Escape
   закрывают её; клик по чекбоксу внутри панели её не закрывает. */
(() => {
  const form = document.querySelector('[data-users-filters]');
  if (!form) return;

  const filters = Array.from(form.querySelectorAll('details.users-filter'));
  if (!filters.length) return;

  const closeAll = (except) => {
    filters.forEach((item) => {
      if (item !== except && item.open) item.open = false;
    });
  };

  // Открыли одну панель — остальные закрываем. Клик по summary обрабатываем
  // сразу: toggle при быстрых кликах приходит асинхронно, и две панели
  // успевали открыться одновременно. toggle оставлен страховкой для
  // клавиатуры и программного открытия.
  filters.forEach((item) => {
    const summary = item.querySelector('summary');
    if (summary) {
      summary.addEventListener('click', () => {
        if (!item.open) closeAll(item);
      });
    }
    item.addEventListener('toggle', () => {
      if (item.open) closeAll(item);
    });
  });

  // Клик вне панели. Клик по summary или по чекбоксу/подписи внутри
  // details сюда не попадает как «внешний»: target остаётся внутри него.
  document.addEventListener('click', (event) => {
    if (!(event.target instanceof Element)) return;
    if (event.target.closest('details.users-filter')) return;
    closeAll();
  });

  // Escape закрывает открытую панель и возвращает фокус на её заголовок,
  // иначе фокус остаётся на скрытом чекбоксе.
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    const open = filters.filter((item) => item.open);
    if (!open.length) return;
    const active = document.activeElement instanceof Element
      ? document.activeElement.closest('details.users-filter')
      : null;
    open.forEach((item) => { item.open = false; });
    if (active && active.open === false) {
      const summary = active.querySelector('summary');
      if (summary) summary.focus({ preventScroll: true });
    }
  });

  // «Применить» — обычная кнопка submit; перед отправкой просто убираем
  // открытые панели, чтобы они не оставались висеть поверх результата.
  const apply = form.querySelector('[data-users-apply]');
  if (apply) apply.addEventListener('click', () => closeAll());
  form.addEventListener('submit', () => closeAll());
})();
