// Runs before first paint so a dark theme never flashes light. Kept external for the CSP.
;(function () {
  var theme = 'system'
  try { theme = localStorage.getItem('theme') || 'system' } catch { /* storage blocked */ }
  var dark = theme === 'dark' || (theme === 'system' && matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.classList.toggle('dark', dark)
})()
