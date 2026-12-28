// Apply the saved theme before the page paints. A file of its own, not inline: the page allows no inline script.
try { var t = localStorage.getItem('scene.theme'); if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t; } catch (e) {}

// Motion: "full", "calm", or what this computer asks for (Windows "Show animations", macOS "Reduce motion").
// data-motion on <html> is what the styles and the scripts read; sceneMotion() sets it again after a change.
// The Motion setting is kept in this browser as scene.motion: "full", "calm" (Less) or "system" (Auto). Nothing kept:
// the studio (data-app="studio") moves in full, as it did before the setting came back (its owner's computer asks for
// less motion and wants it); the console follows the computer.
(function () {
  var root = document.documentElement;
  var asks = window.matchMedia ? matchMedia('(prefers-reduced-motion: reduce)') : null;
  function set() {
    var saved = '';
    try { saved = localStorage.getItem('scene.motion') || ''; } catch (e) {}
    if (saved !== 'full' && saved !== 'calm' && saved !== 'system') saved = root.dataset.app === 'studio' ? 'full' : 'system';
    root.dataset.motion = saved === 'system' ? (asks && asks.matches ? 'calm' : 'full') : saved;
  }
  set();
  if (asks && asks.addEventListener) asks.addEventListener('change', set);
  // chosen in another tab of this site
  window.addEventListener('storage', function (e) { if (e.key === 'scene.motion' || e.key === null) set(); });
  window.sceneMotion = set;
})();
