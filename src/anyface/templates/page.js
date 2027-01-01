
(function () {
  var UPLOAD_PROGRESS_BYTES = 1024 * 1024;
  var POLL_MS = 700;
  var FAILURES_ALLOWED = 20;

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey) || !event.target.form) return;
    event.preventDefault();
    event.target.form.requestSubmit();
  });

  document.addEventListener("submit", function (event) {
    var button = event.target.querySelector("button[data-busy]");
    if (!button) return;
    if (button.getAttribute("aria-disabled") === "true") {
      event.preventDefault();
      return;
    }
    button.setAttribute("aria-disabled", "true");
    button.dataset.label = button.textContent;
    button.textContent = button.dataset.busy;
    var form = event.target;
    if (selectedBytes(form) < UPLOAD_PROGRESS_BYTES) return;
    event.preventDefault();
    upload(form, button);
  });

  function selectedBytes(form) {
    var total = 0;
    form.querySelectorAll('input[type="file"]').forEach(function (field) {
      Array.from(field.files).forEach(function (file) { total += file.size; });
    });
    return total;
  }

  function resetButton(button) {
    button.removeAttribute("aria-disabled");
    button.textContent = button.dataset.label;
    delete button.dataset.label;
  }

  window.addEventListener("pageshow", function () {
    document.querySelectorAll("button[data-label]").forEach(resetButton);
    document.querySelectorAll(".upload-status").forEach(function (status) { status.textContent = ""; });
  });

  function upload(form, button) {
    var request = new XMLHttpRequest();
    var status = form.querySelector(".upload-status");
    status.textContent = "Uploading...";
    var action = new URL(form.getAttribute("action"), location.href).href;
    request.open("POST", action);
    request.upload.onprogress = function (event) {
      if (event.lengthComputable && event.total) {
        status.textContent = "Uploading " + Math.floor(100 * event.loaded / event.total) + "%";
      }
    };
    request.upload.onload = function () {
      status.textContent = "Upload complete. Running...";
    };
    function failed() {
      resetButton(button);
      status.textContent = "Upload failed. Check your connection and try again.";
    }
    request.onerror = request.onabort = request.ontimeout = failed;
    request.onload = function () {
      if (request.status < 200 || request.status >= 300) {
        resetButton(button);
        status.textContent = "Upload failed (HTTP " + request.status + ").";
      } else if (request.responseURL !== action) {
        location.assign(request.responseURL);
      } else {
        show(request.responseText);
      }
    };
    request.send(new FormData(form));
  }

  function draggingFiles(event) {
    return Boolean(event.dataTransfer) && Array.from(event.dataTransfer.types).includes("Files");
  }

  function dropInput(event) {
    var inputs = Array.from(document.querySelectorAll('form input[type="file"]'));
    if (inputs.length === 1) return inputs[0];
    return inputs.find(function (input) {
      return input.closest(".field").contains(event.target);
    });
  }

  function markDropField(input) {
    var field = input ? input.closest(".field") : null;
    document.querySelectorAll(".field.drag-over").forEach(function (marked) {
      if (marked !== field) marked.classList.remove("drag-over");
    });
    if (field) field.classList.add("drag-over");
  }

  function noteOnlyFirstUsed(input) {
    var note = document.createElement("p");
    note.className = "help drop-note";
    note.setAttribute("role", "status");
    input.after(note);
    note.textContent = "Only " + input.files[0].name + " was used. This field takes one file.";
  }

  document.addEventListener("change", function (event) {
    var input = event.target;
    if (input.type !== "file" || !input.form) return;
    var note = input.parentNode.querySelector(".drop-note");
    if (note) note.remove();
    var form = input.form;
    if (!form.querySelector("button[data-label]")) form.querySelector(".upload-status").textContent = "";
    var total = selectedBytes(form);
    form.querySelectorAll('input[type="file"]').forEach(function (field) {
      field.setCustomValidity("");
      field.parentNode.querySelector(".upload-warning").textContent = "";
    });
    if (total > Number(form.dataset.maxBytes)) {
      var message = "Selected files exceed the " + form.dataset.maxMb + " MB request limit.";
      input.setCustomValidity(message);
      input.parentNode.querySelector(".upload-warning").textContent = message;
    }
  });

  document.addEventListener("dragover", function (event) {
    if (!draggingFiles(event)) return;
    event.preventDefault();
    var input = dropInput(event);
    event.dataTransfer.dropEffect = input ? "copy" : "none";
    markDropField(input);
  });

  document.addEventListener("dragleave", function (event) {
    if (!event.relatedTarget) markDropField(null);
  });

  document.addEventListener("drop", function (event) {
    if (!draggingFiles(event)) return;
    event.preventDefault();
    markDropField(null);
    var input = dropInput(event);
    var files = event.dataTransfer.files;
    if (!input || !files.length) return;
    var extra = !input.multiple && files.length > 1;
    if (extra) {
      var first = new DataTransfer();
      first.items.add(files[0]);
      files = first.files;
    }
    input.files = files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    if (extra) noteOnlyFirstUsed(input);
  });

  function selectText(pre) {
    pre.hidden = false;
    var range = document.createRange();
    range.selectNodeContents(pre);
    var selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }

  function reportCopy(button, ok) {
    var status = button.closest(".output").querySelector(".copy-status");
    button.textContent = ok ? "Copied" : "Copy failed";
    status.textContent = ok
      ? "Copied to the clipboard."
      : "The text is selected. Press Ctrl+C, or Cmd+C on macOS, to copy it.";
    setTimeout(function () {
      button.textContent = button.dataset.label || "Copy";
      status.textContent = "";
    }, 2000);
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest(".output button.copy");
    if (!button) return;
    var output = button.closest(".output");
    var pre = button.dataset.copy === "markdown"
      ? output.querySelector('pre[data-copy="markdown"]')
      : output.querySelector("pre");
    if (!navigator.clipboard) {
      selectText(pre);
      reportCopy(button, false);
      return;
    }
    navigator.clipboard.writeText(pre.textContent).then(
      function () { reportCopy(button, true); },
      function () { selectText(pre); reportCopy(button, false); }
    );
  });

  document.addEventListener("click", function (event) {
    var button = event.target.closest("button[data-checklist]");
    if (!button) return;
    var field = button.closest(".field");
    field.querySelectorAll('input[type="checkbox"]').forEach(function (box) {
      box.checked = button.dataset.checklist === "all";
    });
    field.dispatchEvent(new Event("input"));
  });

  function setupResetButtons() {
    document.querySelectorAll("button[data-default]").forEach(function (button) {
      var field = button.closest(".field");
      var inputs = Array.from(field.querySelectorAll("input, textarea, select"));
      var value = button.dataset.default;
      var choices = field.matches('[role="group"]') ? JSON.parse(value) : null;
      var property = inputs[0].type === "checkbox" ? "checked" : "value";
      var defaults = inputs.map(function (input) {
        if (choices) return choices.includes(input.value);
        if (property === "checked") return value === "true";
        var copy = input.cloneNode(true);
        copy.value = value;
        return copy.value;
      });

      function update() {
        button.hidden = inputs.every(function (input, i) {
          return input[property] === defaults[i];
        });
      }

      field.addEventListener("input", update);
      button.addEventListener("click", function () {
        inputs.forEach(function (input, i) { input[property] = defaults[i]; });
        inputs[0].focus();
        update();
      });
      update();
    });
  }

  function showChecklistActions() {
    document.querySelectorAll(".checklist-actions").forEach(function (actions) {
      actions.hidden = false;
    });
  }

  function localDateValue(input) {
    var now = new Date();
    function pad(value) { return String(value).padStart(2, "0"); }
    var date = now.getFullYear() + "-" + pad(now.getMonth() + 1) + "-" + pad(now.getDate());
    if (input.type === "date") return date;
    return date + "T" + pad(now.getHours()) + ":" + pad(now.getMinutes()) + ":" + pad(now.getSeconds());
  }

  function isWithinDateLimits(input, value) {
    var check = document.createElement("input");
    check.type = input.type;
    check.min = input.min;
    check.max = input.max;
    check.step = input.step;
    check.value = value;
    return !check.validity.rangeUnderflow && !check.validity.rangeOverflow;
  }

  function showTodayButtons() {
    document.querySelectorAll("button[data-fill-today]").forEach(function (button) {
      if (button.dataset.ready) return;
      var input = button.parentNode.querySelector("input");
      if (!input) {
        button.remove();
        return;
      }

      var value = localDateValue(input);
      if (!isWithinDateLimits(input, value)) {
        button.remove();
        return;
      }

      button.dataset.ready = "true";
      button.hidden = false;
      button.addEventListener("click", function () {
        var current = localDateValue(input);
        if (!isWithinDateLimits(input, current)) {
          button.remove();
          return;
        }
        input.value = current;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      });
    });
  }

  function showCopyButtons() {
    document.querySelectorAll(".output button.copy").forEach(function (button) {
      button.hidden = false;
    });
  }

  function showImageDimensions() {
    document.querySelectorAll(".result .file img").forEach(function (image) {
      var note = image.parentNode.querySelector(".file-dimensions");
      if (!note) return;

      function update() {
        var width = image.naturalWidth;
        var height = image.naturalHeight;
        if (!width || !height) return;
        note.textContent = width + " x " + height + " px";
        note.hidden = false;
      }

      image.addEventListener("load", update);
      if (image.complete) update();
    });
  }

  function follow(failures) {
    if (!document.querySelector("[data-live]")) return;
    setTimeout(function () {
      fetch(location.href, { credentials: "same-origin", cache: "no-store" })
        .then(function (response) {
          if (response.redirected || !response.ok) {
            location.reload();
            return null;
          }
          return response.text();
        })
        .then(function (text) {
          if (text !== null) show(text);
        })
        .catch(function () {
          if (failures < FAILURES_ALLOWED) follow(failures + 1);
        });
    }, POLL_MS);
  }

  function show(text) {
    var next = new DOMParser().parseFromString(text, "text/html");
    var current = document.querySelector("[data-live]");
    var update = next.querySelector("[data-live]");
    if (update) {
      ["progress", ".status", ".items", ".elapsed"].forEach(function (selector) {
        var before = current.querySelector(selector);
        var after = update.querySelector(selector);
        if (before && after && before.outerHTML !== after.outerHTML) before.replaceWith(after);
      });
      follow(0);
      return;
    }
    document.title = next.title;
    document.querySelector("main").replaceWith(next.querySelector("main"));
    showCopyButtons();
    showChecklistActions();
    showTodayButtons();
    setupResetButtons();
    showImageDimensions();
    var invalid = document.querySelector("[aria-invalid]");
    if (invalid) invalid.focus();
    var result = document.querySelector(".result");
    if (result) {
      result.tabIndex = -1;
      result.focus();
    }
  }

  showCopyButtons();
  showChecklistActions();
  showTodayButtons();
  setupResetButtons();
  showImageDimensions();
  follow(0);
})();
