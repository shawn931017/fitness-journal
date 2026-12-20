/* 健身月記：少量前端互動（加減按鈕、組間送出與重送、圖表點選） */
(function () {
  "use strict";
  var FJ = (window.FJ = {});

  /* ---------- 加減按鈕 ---------- */
  document.addEventListener("click", function (e) {
    var b = e.target.closest("button.step");
    if (!b) return;
    var input = document.getElementById(b.dataset.target);
    if (!input) return;
    var raw = (input.value || "").replace(",", ".").trim();
    var delta = parseFloat(b.dataset.delta);
    var v;
    if (raw === "" && b.dataset.empty) {
      v = parseFloat(b.dataset.empty);
    } else {
      v = (parseFloat(raw) || 0) + delta;
    }
    var min = b.dataset.min ? parseFloat(b.dataset.min) : 0;
    v = Math.max(min, Math.round(v * 100) / 100);
    input.value = String(v);
  });

  /* ---------- 複製網址 ---------- */
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-copy]");
    if (!b) return;
    var el = document.querySelector(b.dataset.copy);
    if (!el || !navigator.clipboard) return;
    navigator.clipboard.writeText(el.textContent.trim()).then(function () {
      var old = b.textContent;
      b.textContent = "已複製";
      setTimeout(function () { b.textContent = old; }, 1500);
    });
  });

  /* ---------- 提示訊息自動淡出 ---------- */
  document.querySelectorAll(".flash-ok").forEach(function (el) {
    setTimeout(function () { el.classList.add("fade"); }, 2500);
  });

  /* ---------- 組間休息倒數 ----------
   * 結束時間存在 localStorage，所以換到下一個動作的頁面、鎖螢幕再打開都會接著算。
   * 時間到：Android 會震動；iPhone 的 Safari 不支援震動，改成嗶聲（靜音模式下聽不到）＋畫面閃一下。 */
  var RT_END = "fj-rest-end", RT_TOTAL = "fj-rest-total", RT_DEF = "fj-rest-default", RT_DONE = "fj-rest-alerted";
  var rt = document.getElementById("rest-timer");
  var rtLoop = null, actx = null;

  function restDefault() {
    var v = parseInt(localStorage.getItem(RT_DEF), 10);
    return v >= 15 && v <= 600 ? v : 90;
  }
  function mmss(sec) {
    return Math.floor(sec / 60) + ":" + ("0" + (sec % 60)).slice(-2);
  }
  function unlockAudio() {
    // iOS 只允許在使用者點擊時啟動聲音，所以在按「儲存」或點畫面時先準備好
    try {
      var C = window.AudioContext || window.webkitAudioContext;
      if (!C) return;
      if (!actx) actx = new C();
      if (actx.state === "suspended") actx.resume();
    } catch (err) { actx = null; }
  }
  function beep() {
    if (!actx) return;
    try {
      var t = actx.currentTime;
      [0, 0.28, 0.56].forEach(function (d) {
        var o = actx.createOscillator(), g = actx.createGain();
        o.frequency.value = 880;
        g.gain.setValueAtTime(0.0001, t + d);
        g.gain.exponentialRampToValueAtTime(0.35, t + d + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, t + d + 0.2);
        o.connect(g); g.connect(actx.destination);
        o.start(t + d); o.stop(t + d + 0.22);
      });
    } catch (err) { /* 沒聲音也沒關係，畫面還是會提示 */ }
  }
  function restTick() {
    if (!rt) return;
    var end = parseInt(localStorage.getItem(RT_END), 10);
    var now = Date.now();
    if (!end || now - end > 60000) {  // 沒在倒數，或結束超過 1 分鐘就收起來
      if (end) localStorage.removeItem(RT_END);
      rt.hidden = true;
      document.body.classList.remove("has-rest");
      clearInterval(rtLoop); rtLoop = null;
      return;
    }
    rt.hidden = false;
    document.body.classList.add("has-rest");
    if (!rtLoop) rtLoop = setInterval(restTick, 250);
    var total = parseInt(localStorage.getItem(RT_TOTAL), 10) || restDefault();
    var left = Math.ceil((end - now) / 1000);
    rt.querySelector(".rt-def").textContent = "預設 " + mmss(restDefault());
    if (left > 0) {
      rt.classList.remove("over");
      rt.querySelector(".rt-time").textContent = mmss(left);
      rt.querySelector(".rt-bar i").style.width = Math.max(0, Math.min(100, left / total * 100)) + "%";
      return;
    }
    rt.classList.add("over");
    rt.querySelector(".rt-time").textContent = "時間到，上吧！";
    rt.querySelector(".rt-bar i").style.width = "0%";
    if (localStorage.getItem(RT_DONE) !== String(end)) {
      localStorage.setItem(RT_DONE, String(end));
      if (now - end < 5000) {  // 剛好在畫面上才提醒；過很久才打開就不嗶了
        if (navigator.vibrate) navigator.vibrate([300, 150, 300]);
        beep();
      }
    }
  }
  FJ.startRest = function () {
    var total = restDefault();
    unlockAudio();
    localStorage.setItem(RT_TOTAL, String(total));
    localStorage.setItem(RT_END, String(Date.now() + total * 1000));
    localStorage.removeItem(RT_DONE);
    restTick();
  };
  if (rt) {
    rt.addEventListener("click", function (e) {
      var b = e.target.closest("[data-rest]");
      if (!b) return;
      if (b.dataset.rest === "stop") {
        localStorage.removeItem(RT_END);
      } else {
        var delta = parseInt(b.dataset.rest, 10);
        var end = parseInt(localStorage.getItem(RT_END), 10) || Date.now();
        var total = parseInt(localStorage.getItem(RT_TOTAL), 10) || restDefault();
        if (end < Date.now()) end = Date.now();  // 時間到了再按 +15 → 從現在起再多休 15 秒
        end += delta * 1000;
        if (end <= Date.now()) { localStorage.removeItem(RT_END); restTick(); return; }
        localStorage.setItem(RT_END, String(end));
        localStorage.setItem(RT_TOTAL, String(Math.max(15, total + delta)));
        localStorage.removeItem(RT_DONE);
        // 記住調整過的長度，下一組就從這個秒數開始
        localStorage.setItem(RT_DEF, String(Math.max(15, Math.min(600, restDefault() + delta))));
        unlockAudio();
      }
      restTick();
    });
    document.addEventListener("touchend", function () { if (!rt.hidden) unlockAudio(); }, { passive: true });
    document.addEventListener("visibilitychange", restTick);
    window.addEventListener("storage", function (e) { if (e.key && e.key.indexOf("fj-rest") === 0) restTick(); });
    restTick();
  }

  /* ---------- 組間記錄：送出失敗時保留內容、標示「尚未儲存」 ---------- */
  var form = document.getElementById("set-form");
  if (form) initSetForm(form);

  function newId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
  }

  function initSetForm(form) {
    var backfill = form.dataset.day || "";  // 有值＝補記那一天；草稿分開存，不會混到今天
    var key = "fj-unsaved-" + form.dataset.ex + (backfill ? "-" + backfill : "");
    var status = document.getElementById("save-status");
    var btn = document.getElementById("save-btn");
    var f = form.elements;
    var pending = false;

    function show(kind, html) {
      status.className = "save-status " + (kind || "");
      status.innerHTML = html || "";
    }

    // 上次沒送出成功（例如關掉 App）→ 放回欄位
    var draft = null;
    try { draft = JSON.parse(localStorage.getItem(key) || "null"); } catch (err) { draft = null; }
    if (draft) {
      f.weight.value = draft.weight;
      f.reps.value = draft.reps;
      f.is_warmup.checked = !!draft.warm;
      f.client_id.value = draft.client_id;
      show("unsaved", "<strong>尚未儲存</strong>上次這一組沒有存進去，數值已放回欄位，請按「重新送出」。");
      btn.textContent = "重新送出";
    } else {
      f.client_id.value = newId();
    }

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      if (pending) return;
      pending = true;
      unlockAudio();  // 趁這次點擊先準備好聲音，倒數結束才嗶得出來（iOS 限制）
      var data = new FormData(form);
      localStorage.setItem(key, JSON.stringify({
        weight: f.weight.value, reps: f.reps.value, warm: f.is_warmup.checked, client_id: f.client_id.value,
      }));
      btn.disabled = true;
      btn.textContent = "儲存中…";
      show("", "");

      var ctrl = window.AbortController ? new AbortController() : null;
      var timer = setTimeout(function () { if (ctrl) ctrl.abort(); }, 15000);

      fetch(form.action, {
        method: "POST", body: data, credentials: "same-origin",
        headers: { "X-Requested-With": "fetch" }, signal: ctrl ? ctrl.signal : undefined,
      })
        .then(function (res) {
          return res.json().catch(function () { return null; }).then(function (json) {
            return { res: res, json: json };
          });
        })
        .then(function (r) {
          if (r.res.ok && r.json && r.json.ok) {
            localStorage.removeItem(key);
            document.getElementById("today-sets").innerHTML = r.json.html;
            document.getElementById("next-label").textContent = r.json.next_label;
            f.client_id.value = newId();
            f.is_warmup.checked = false;
            btn.textContent = "儲存這一組";
            if (r.json.pr) {
              var strong = document.createElement("strong");
              strong.textContent = "🏆 " + r.json.pr;  // 用 textContent，不把文字當 HTML
              show("ok pr", "");
              status.appendChild(strong);
              if (navigator.vibrate) navigator.vibrate([60, 60, 60, 60, 120]);
            } else {
              show("ok", "已儲存 ✓");
              if (navigator.vibrate) navigator.vibrate(30);
            }
            if (!backfill) FJ.startRest();
            setTimeout(function () { if (status.classList.contains("ok")) show("", ""); }, r.json.pr ? 6000 : 2500);
          } else if (r.res.status === 400 && r.json) {
            localStorage.removeItem(key);
            btn.textContent = "儲存這一組";
            show("error", r.json.error);
          } else {
            var msg = (r.json && r.json.error) || "伺服器沒有回應（" + r.res.status + "）。";
            throw new Error(msg);
          }
        })
        .catch(function (err) {
          var reason = err && err.name === "AbortError" ? "連線逾時。"
            : (err && err.message && err.message.indexOf("登入") >= 0 ? err.message : "網路連線失敗。");
          btn.textContent = "重新送出";
          show("unsaved", "<strong>尚未儲存</strong>" + reason + "數值仍在欄位中，網路恢復後按「重新送出」。");
        })
        .then(function () {
          clearTimeout(timer);
          pending = false;
          btn.disabled = false;
        });
    });
  }

  /* ---------- 飲食（分早餐／午餐／晚餐／宵夜／其他）：邊打字邊試算熱量與營養素 ---------- */
  var mealBox = document.querySelector("fieldset[data-nutrition-preview]");
  if (mealBox) {
    var target = document.getElementById("nutrition-preview");
    var mealInputs = Array.prototype.slice.call(mealBox.querySelectorAll("input"));
    var mealForm = mealBox.closest("form");
    var timer = null, seq = 0;
    var draftKey = "fj-food-draft-" + ((mealForm.elements.date || {}).value || "");
    var snapshot = function () {
      var o = {};
      mealInputs.forEach(function (el) { o[el.name] = el.value; });
      return JSON.stringify(o);
    };
    // 尚未儲存就跑去新增食物 → 回來時把剛才打的內容放回去
    var foodDraft = null;
    try { foodDraft = JSON.parse(localStorage.getItem(draftKey) || "null"); } catch (err) { foodDraft = null; }
    localStorage.removeItem(draftKey);
    if (foodDraft && typeof foodDraft === "object" && JSON.stringify(foodDraft) !== snapshot()) {
      mealInputs.forEach(function (el) { if (el.name in foodDraft) el.value = foodDraft[el.name]; });
      var note = document.createElement("p");
      note.className = "hint unsaved-note";
      note.textContent = "已放回剛才輸入的內容，記得按「儲存」。";
      mealBox.parentNode.insertBefore(note, mealBox.nextSibling);
      setTimeout(function () { mealBox.dispatchEvent(new Event("input")); }, 0);
    }
    var initialMeals = snapshot();
    document.addEventListener("click", function (e) {
      if (e.target.closest("#nutrition-preview a") && snapshot() !== initialMeals) {
        localStorage.setItem(draftKey, snapshot());
      }
    });
    // 常吃的食物：點一下加進那一餐（已經有的不重複加）
    mealBox.addEventListener("click", function (e) {
      var chip = e.target.closest(".food-chip");
      if (!chip) return;
      var box = chip.closest(".food-chips");
      var input = mealBox.querySelector('input[name="' + box.dataset.for + '"]');
      if (!input) return;
      var food = chip.dataset.food;
      var parts = input.value.split(/[、，,；;]/).map(function (s) { return s.trim(); }).filter(Boolean);
      if (parts.indexOf(food) < 0) {
        parts.push(food);
        input.value = parts.join("、");
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
      chip.classList.add("used");
    });
    mealBox.addEventListener("input", function () {
      clearTimeout(timer);
      timer = setTimeout(function () {
        var mine = ++seq;
        var body = new FormData();
        mealInputs.forEach(function (el) { body.append(el.name, el.value); });
        body.append("date", (mealForm.elements.date || {}).value || "");
        fetch(mealBox.dataset.nutritionPreview, {
          method: "POST", body: body, credentials: "same-origin", headers: { "X-Requested-With": "fetch" },
        })
          .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
          .then(function (html) { if (mine === seq) target.innerHTML = html; })
          .catch(function () { /* 離線時不試算，儲存後仍會計算 */ });
      }, 450);
    });
  }

  /* ---------- 用份量估：選幾碗飯、幾個手掌的肉，組成「白飯1.5碗、雞肉1掌」填進那一餐 ---------- */
  var portion = document.getElementById("portion-panel");
  if (portion && mealBox) {
    var pOpen = document.getElementById("portion-open");
    var pAdd = document.getElementById("portion-add");
    var pMsg = document.getElementById("portion-msg");
    var pTitle = document.getElementById("portion-title");
    var pMeal = "dinner", pOil = 2, pWord = "";

    var press = function (sel, on) {
      portion.querySelectorAll(sel).forEach(function (b) { b.setAttribute("aria-pressed", String(on(b))); });
    };
    var portionText = function () {
      var parts = [];
      portion.querySelectorAll(".portion-row").forEach(function (row) {
        var n = parseFloat(row.querySelector("output").textContent) || 0;
        if (n > 0) parts.push(row.dataset.food + n + row.dataset.unit);
      });
      if (parts.length && pOil > 0) parts.push("炒菜油" + pOil + "茶匙");
      return parts.join("、");
    };
    var drawPortion = function () {
      press("[data-meal]", function (b) { return b.dataset.meal === pMeal; });
      press("[data-oil]", function (b) { return Number(b.dataset.oil) === pOil; });
      var label = portion.querySelector('[data-meal="' + pMeal + '"]').textContent;
      pTitle.textContent = pWord ? "用份量估「" + pWord + "」" : "用份量估";
      pAdd.textContent = (pWord ? "換成這些份量・" : "加到") + label;
      pAdd.disabled = !portionText();
    };
    var openPortion = function (meal, word) {
      pMeal = meal || pMeal;
      pWord = word || "";
      pOil = 2;
      pMsg.textContent = "";
      portion.querySelectorAll("output").forEach(function (o) { o.textContent = "0"; });
      portion.hidden = false;
      pOpen.setAttribute("aria-expanded", "true");
      drawPortion();
      portion.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    var closePortion = function () {
      portion.hidden = true;
      pOpen.setAttribute("aria-expanded", "false");
    };
    // 把查不到的那道菜（連同前面的「一坨」「兩份」）換成份量；找不到就加在最後面
    var putPortion = function (old, text) {
      if (pWord && old.indexOf(pWord) >= 0) {
        var esc = pWord.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        var re = new RegExp("(?:[0-9.]+|[一二兩三四五六七八九十半]+)?(?:個|坨|堆|份|盤|碗|塊|片)?" + esc);
        return old.replace(re, function () { return "、" + text + "、"; })
          .replace(/[、，,；;\s]*、[、，,；;\s]*/g, "、").replace(/^、|、$/g, "");
      }
      return old.trim() ? old.trim().replace(/[、，,；;]+$/, "") + "、" + text : text;
    };

    pOpen.addEventListener("click", function () {
      if (portion.hidden) openPortion(pMeal, ""); else closePortion();
    });
    document.getElementById("portion-cancel").addEventListener("click", closePortion);
    document.addEventListener("click", function (e) {
      var b = e.target.closest("[data-portion-word]");
      if (b) openPortion(b.dataset.portionMeal, b.dataset.portionWord);
    });
    portion.addEventListener("click", function (e) {
      var b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.portionStep) {
        var out = b.parentNode.querySelector("output");
        var v = (parseFloat(out.textContent) || 0) + parseFloat(b.dataset.portionStep);
        out.textContent = String(Math.max(0, Math.min(10, v)));
      } else if (b.dataset.meal) {
        pMeal = b.dataset.meal;
        pWord = "";
      } else if (b.dataset.oil) {
        pOil = Number(b.dataset.oil);
      } else {
        return;
      }
      drawPortion();
    });
    pAdd.addEventListener("click", function () {
      var input = mealBox.querySelector('input[name="' + pMeal + '"]');
      var next = putPortion(input.value, portionText());
      if (next.length > input.maxLength) {
        pMsg.textContent = "這一餐的字數太多，放不下。請先刪掉一些內容。";
        return;
      }
      input.value = next;
      closePortion();
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  }

  /* ---------- 月回顧：畫圖、點資料點看當天全部組別 ---------- */
  FJ.initReview = function () {
    var reviewForm = document.getElementById("review-form");
    if (reviewForm) reviewForm.addEventListener("change", function () { reviewForm.submit(); });

    var cfg = { responsive: true, displayModeBar: false };
    ["train", "weight", "food"].forEach(function (name) {
      var holder = document.getElementById("fig-" + name);
      var el = document.getElementById("chart-" + name);
      if (!holder || !el || !window.Plotly) return;
      var fig = JSON.parse(holder.textContent);
      Plotly.newPlot(el, fig.data, fig.layout, cfg).then(function () {
        el.on("plotly_click", function (ev) {
          var p = ev.points && ev.points[0];
          if (p && p.customdata) FJ.showDay(p.customdata);
        });
      });
    });

    document.addEventListener("click", function (e) {
      var a = e.target.closest("[data-day]");
      if (a) { e.preventDefault(); FJ.showDay(a.dataset.day); return; }
      if (e.target.closest("[data-close-panel]")) {
        var panel = document.getElementById("day-panel");
        if (panel) panel.hidden = true;
      }
    });
  };

  FJ.showDay = function (day) {
    var panel = document.getElementById("day-panel");
    if (!panel) { location.href = "/day/" + day; return; }
    panel.hidden = false;
    panel.innerHTML = '<p class="muted">載入中…</p>';
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
    fetch(panel.dataset.url.replace("DAY", encodeURIComponent(day)), {
      credentials: "same-origin", headers: { "X-Requested-With": "fetch" },
    })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) {
        panel.innerHTML = html;
        panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
      })
      .catch(function () { panel.innerHTML = '<p class="muted">載入失敗，請稍後再試。</p>'; });
  };
})();
