/* Progressive-enhancement C/C++ syntax highlighting using vendored Prism 1.30.0 (manual mode).
   Strict CSP (script-src 'self'), zero inline configuration, high-contrast tokens on dark & light themes. */
(function () {
  "use strict";
  var doc = document;
  var MAX_LEN = 30000;
  var EAGER = 6;

  function eligible(code) {
    if (code.getAttribute("data-hl")) return false;
    if (code.textContent.length > MAX_LEN) return false;
    var cls = code.getAttribute("class") || "";
    return /\b(?:lang|language)-(?:c|cpp|c\+\+|cc|cxx|h|hpp)\b/i.test(cls);
  }

  function run(code) {
    if (code.getAttribute("data-hl")) return;
    code.setAttribute("data-hl", "1");
    code.classList.add("language-cpp");
    try {
      window.Prism.highlightElement(code, false);
    } catch (_) {}
  }

  function init() {
    if (!window.Prism || !window.Prism.languages || !window.Prism.languages.cpp) return;
    var list = Array.prototype.filter.call(doc.querySelectorAll("pre > code"), eligible);
    if (list.length <= EAGER || !("IntersectionObserver" in window)) {
      list.forEach(run);
      return;
    }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) {
          io.unobserve(e.target);
          run(e.target);
        }
      });
    }, { rootMargin: "300px 0px" });
    list.forEach(function (c) { io.observe(c); });
  }

  init();
})();
