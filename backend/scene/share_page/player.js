// The public link's player (/s/<token>, api/shares.py): the same controls as the studio's /v page, built from the page's
// own <video>. Play and pause, a timeline that can be dragged, time and length, volume and mute, speed, full screen.
// Space plays and pauses, the arrow keys move 5 seconds. Nothing starts by itself. The first play counts one view.
// Everything is made with DOM calls: no HTML text, no inline style (the page's Content-Security-Policy forbids both).
(function () {
  'use strict';
  var SVG = 'http://www.w3.org/2000/svg';
  var ICONS = {
    play: 'M8 5.5v13l11-6.5z',
    pause: 'M8 5h3v14H8zM13 5h3v14h-3z',
    volume: 'M4 9.5h3.5L12 5.5v13l-4.5-4H4zM15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11',
    mute: 'M4 9.5h3.5L12 5.5v13l-4.5-4H4zM16 9.5l5 5M21 9.5l-5 5',
    full: 'M14 4h6v6M20 4l-6 6M10 20H4v-6M4 20l6-6',
    exit: 'M20 4l-6 6M14 4v6h6M4 20l6-6M10 20v-6H4',
  };
  var token = location.pathname.split('/')[2] || '';

  function icon(name) {
    var svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '1.6');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    var path = document.createElementNS(SVG, 'path');
    path.setAttribute('d', ICONS[name]);
    svg.appendChild(path);
    return svg;
  }
  function button(label, name) {
    var b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('aria-label', label);
    b.title = label;
    b.appendChild(icon(name));
    return b;
  }
  function setIcon(b, name, label) {
    b.replaceChildren(icon(name));
    b.setAttribute('aria-label', label);
    b.title = label;
  }
  function clock(s) {
    if (!isFinite(s) || s < 0) s = 0;
    var whole = Math.floor(s);
    return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
  }

  function counted() {
    if (counted.done || !token) return;
    counted.done = true;
    fetch('/api/shared/' + encodeURIComponent(token) + '/view', { method: 'POST', credentials: 'omit' }).catch(
      function () {},
    );
  }

  function player(box) {
    var media = box.querySelector('video, audio');
    if (!media) return;
    var video = media.tagName === 'VIDEO';
    media.controls = false;
    media.removeAttribute('autoplay');
    media.muted = false;

    var note = document.createElement('div');
    note.className = 'note';
    note.setAttribute('role', 'alert');
    note.hidden = true;
    box.appendChild(note);
    var big = null;
    if (video) {
      big = button('Play', 'play');
      big.className = 'big-play';
      box.appendChild(big);
    }

    var bar = document.createElement('div');
    bar.className = 'bar';
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', 'Player');
    var play = button('Play', 'play');
    var now = document.createElement('span');
    now.className = 'time';
    now.textContent = '0:00';
    var line = document.createElement('input');
    line.type = 'range';
    line.className = 'timeline';
    line.min = '0';
    line.max = '0';
    line.step = '0.1';
    line.value = '0';
    line.setAttribute('aria-label', 'Timeline');
    var length = document.createElement('span');
    length.className = 'time';
    length.textContent = '0:00';
    var mute = button('Mute', 'volume');
    var volume = document.createElement('input');
    volume.type = 'range';
    volume.className = 'volume';
    volume.min = '0';
    volume.max = '1';
    volume.step = '0.05';
    volume.value = '1';
    volume.setAttribute('aria-label', 'Volume');
    var speed = document.createElement('select');
    speed.setAttribute('aria-label', 'Speed');
    [0.5, 1, 1.25, 1.5, 2].forEach(function (rate) {
      var o = document.createElement('option');
      o.value = String(rate);
      o.textContent = rate + '×';
      if (rate === 1) o.selected = true;
      speed.appendChild(o);
    });
    bar.append(play, now, line, length, mute, volume, speed);
    var full = null;
    if (video && document.fullscreenEnabled) {
      full = button('Full screen', 'full');
      bar.appendChild(full);
    }
    box.after(bar);

    var dragging = false;
    function toggle() {
      if (media.paused) {
        media.play().catch(function () {});
      } else media.pause();
    }
    function jump(by) {
      if (!isFinite(media.duration)) return;
      media.currentTime = Math.min(media.duration, Math.max(0, media.currentTime + by));
    }
    function fail(words) {
      box.classList.remove('loading');
      note.textContent = words;
      note.hidden = false;
      if (big) big.hidden = true;
    }
    play.addEventListener('click', toggle);
    if (big) big.addEventListener('click', toggle);
    if (video) media.addEventListener('click', toggle);
    media.addEventListener('play', function () {
      setIcon(play, 'pause', 'Pause');
      if (big) big.hidden = true;
      counted();
    });
    media.addEventListener('pause', function () {
      setIcon(play, 'play', 'Play');
      if (big) big.hidden = false;
    });
    media.addEventListener('loadedmetadata', function () {
      line.max = String(media.duration || 0);
      length.textContent = clock(media.duration);
      if (video && media.videoHeight > media.videoWidth) box.classList.add('portrait');
    });
    media.addEventListener('timeupdate', function () {
      now.textContent = clock(media.currentTime);
      if (!dragging) line.value = String(media.currentTime);
    });
    media.addEventListener('waiting', function () {
      box.classList.add('loading');
    });
    media.addEventListener('canplay', function () {
      box.classList.remove('loading');
    });
    media.addEventListener('playing', function () {
      box.classList.remove('loading');
    });
    media.addEventListener('volumechange', function () {
      var off = media.muted || media.volume === 0;
      setIcon(mute, off ? 'mute' : 'volume', off ? 'Unmute' : 'Mute');
      volume.value = String(media.muted ? 0 : media.volume);
    });
    media.addEventListener('error', function () {
      fetch(media.currentSrc || media.src, { headers: { Range: 'bytes=0-0' } })
        .then(function (r) {
          fail(
            r.ok
              ? 'This video can’t play in this browser.'
              : r.status === 404
                ? 'The video file is missing.'
                : 'The video could not be loaded.',
          );
        })
        .catch(function () {
          fail('The video could not be loaded.');
        });
    });
    line.addEventListener('input', function () {
      dragging = true;
      now.textContent = clock(Number(line.value));
    });
    line.addEventListener('change', function () {
      media.currentTime = Number(line.value);
      dragging = false;
    });
    mute.addEventListener('click', function () {
      media.muted = !media.muted;
      if (!media.muted && media.volume === 0) media.volume = 1;
    });
    volume.addEventListener('input', function () {
      media.volume = Number(volume.value);
      media.muted = media.volume === 0;
    });
    speed.addEventListener('change', function () {
      media.playbackRate = Number(speed.value);
    });
    // full screen shows the picture and its controls together (the stage holds both); its button follows
    var whole = box.parentElement;
    if (full) {
      full.addEventListener('click', function () {
        if (document.fullscreenElement) document.exitFullscreen().catch(function () {});
        else whole.requestFullscreen().catch(function () {});
      });
      document.addEventListener('fullscreenchange', function () {
        var on = document.fullscreenElement === whole;
        setIcon(full, on ? 'exit' : 'full', on ? 'Exit full screen' : 'Full screen');
      });
    }
    document.addEventListener('keydown', function (e) {
      var t = e.target;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (t && t.closest && t.closest('input:not([type=range]), textarea, select, a')) return;
      if (e.key === ' ' || e.key === 'k') {
        if (t && t.tagName === 'BUTTON' && t !== play && t !== big) return; // a button reached by Tab presses itself
        e.preventDefault();
        toggle();
      } else if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && !(t && t.type === 'range')) {
        e.preventDefault();
        jump(e.key === 'ArrowLeft' ? -5 : 5);
      }
    });
  }

  function share() {
    var b = document.querySelector('[data-share]');
    var said = document.querySelector('[data-said]');
    var field = document.querySelector('[data-link]');
    if (!b) return;
    if (typeof navigator.share === 'function') b.textContent = 'Share…';
    b.addEventListener('click', function () {
      var link = location.href.split(/[?#]/)[0];
      if (typeof navigator.share === 'function') {
        navigator.share({ title: 'Shared video', url: link }).catch(function () {});
        return;
      }
      var shown = function () {
        if (!field) return;
        field.value = link;
        field.hidden = false;
        field.focus();
        field.select();
      };
      if (navigator.clipboard && navigator.clipboard.writeText)
        navigator.clipboard.writeText(link).then(function () {
          if (said) said.textContent = 'Link copied';
        }, shown);
      else shown();
    });
  }

  document.querySelectorAll('[data-player]').forEach(player);
  share();
})();
