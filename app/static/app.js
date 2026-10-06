/*
 * Progressive enhancement only. Every rule here is also enforced on
 * the server; the page works with scripting disabled.
 */
(function () {
  "use strict";

  // ---- Request form: lifecycle filters the resource list -------------
  var picker = document.getElementById("resource-picker");
  if (picker) {
    var lifecycleInputs = document.querySelectorAll('input[name="lifecycle"]');
    var scopeInputs = document.querySelectorAll('input[name="scope"]');
    var resources = picker.querySelectorAll(".resource");
    var count = document.getElementById("resource-count");

    function currentLifecycle() {
      var chosen = document.querySelector('input[name="lifecycle"]:checked');
      return chosen ? chosen.value : "";
    }

    function currentScope() {
      var chosen = document.querySelector('input[name="scope"]:checked');
      return chosen ? chosen.value : "all";
    }

    function sync() {
      var lifecycle = currentLifecycle();
      var selectedScope = currentScope();
      var visible = 0;
      var checked = 0;

      resources.forEach(function (el) {
        var applies = el.dataset.lifecycles.split(" ").indexOf(lifecycle) !== -1;
        el.hidden = !applies;
        var box = el.querySelector("input");
        if (!applies) { box.checked = false; }
        if (applies) { visible += 1; if (box.checked) { checked += 1; } }
      });

      picker.dataset.scope = selectedScope;
      picker.hidden = selectedScope !== "selected";
      if (count) {
        count.textContent = checked + " of " + visible + " resources selected for " + lifecycle + "ing.";
      }
    }

    lifecycleInputs.forEach(function (el) { el.addEventListener("change", sync); });
    scopeInputs.forEach(function (el) { el.addEventListener("change", sync); });
    resources.forEach(function (el) { el.addEventListener("change", sync); });
    sync();
  }

  // ---- Confirmation phrase gates the production button ----------------
  var phraseInput = document.querySelector("[data-confirmation-phrase]");
  if (phraseInput) {
    var form = phraseInput.form;
    var button = form.querySelector('button[type="submit"]');
    function gate() {
      button.disabled = phraseInput.value.trim() !== phraseInput.dataset.confirmationPhrase;
    }
    phraseInput.addEventListener("input", gate);
    gate();
  }

  // ---- Submit buttons: prevent double submission -----------------------
  document.querySelectorAll("form").forEach(function (form) {
    form.addEventListener("submit", function () {
      var button = form.querySelector("[data-submit-once]");
      if (!button) { return; }
      window.setTimeout(function () {
        button.disabled = true;
        button.textContent = "Working…";
      }, 0);
    });
  });

  // ---- Move focus to validation messages -------------------------------
  var alertBox = document.getElementById("form-errors") || document.getElementById("plan-errors");
  if (alertBox) { alertBox.focus(); }
})();
