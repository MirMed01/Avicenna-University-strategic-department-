// Экзамен ординатора: обратный отсчёт и автосохранение ответа (без него ответ сохраняется при переходе).
(function () {
  var t = document.getElementById("exam-timer");
  if (t) {
    var end = parseInt(t.dataset.deadline, 10) * 1000;
    var tick = function () {
      var s = Math.max(0, Math.round((end - Date.now()) / 1000));
      t.textContent = Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2);
      t.classList.toggle("low", s < 300);
      if (s === 0) { window.location.reload(); return; }
      setTimeout(tick, 1000);
    };
    tick();
  }
  var f = document.getElementById("exam-form"), note = document.getElementById("exam-saved"), timer = null;
  if (!f) return;
  var save = function () {
    var data = new FormData(f);
    fetch(f.action || window.location.href, {method: "POST", body: data, headers: {"X-Autosave": "1"}, credentials: "same-origin"})
      .then(function (r) { if (note) note.textContent = r.ok ? (note.dataset.ok || "✓") : ""; })
      .catch(function () { if (note) note.textContent = ""; });
  };
  f.addEventListener("change", save);
  f.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(save, 1500); });
})();
