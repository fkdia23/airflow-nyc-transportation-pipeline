"use strict";

// Intégration de carte.html dans une page du même domaine, comme l'article du portfolio :
// la carte reprend le thème clair ou sombre de la page et ajuste la hauteur de son iframe.
(() => {
  let frame = null;
  try {
    frame = window.frameElement; // null hors d'un iframe, ou sur un autre domaine
  } catch {
    return;
  }
  if (!frame) return;

  const host = frame.ownerDocument.documentElement;
  const syncTheme = () => {
    const { theme } = host.dataset;
    if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  };
  syncTheme();
  new MutationObserver(syncTheme).observe(host, { attributes: true, attributeFilter: ["data-theme"] });

  const main = document.querySelector("main");
  new ResizeObserver(() => {
    frame.style.height = `${Math.ceil(main.getBoundingClientRect().height)}px`;
  }).observe(main);
})();
