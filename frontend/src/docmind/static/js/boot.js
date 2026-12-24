// Runs in <head>, before the first paint: applies the saved theme, text size and sidebar state
// to <html>, so the page does not flash. htmx swaps only <body>: these attributes stay.
(function () {
  function read(key, fallback) {
    try {
      var v = JSON.parse(localStorage.getItem(key) || 'null')
      return v == null ? fallback : v
    } catch (e) {
      return fallback
    }
  }
  var root = document.documentElement
  var theme = read('docmind.theme', 'system')
  if (theme === 'system') theme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  root.dataset.theme = theme
  root.dataset.text = read('docmind.textSize', 'md')
  root.dataset.sidebar = read('docmind.sidebarCollapsed', false) ? 'collapsed' : 'open'
})()
