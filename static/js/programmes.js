// Programmes & Courses: wizard helpers, the lesson editor, the quiz builder
// and the quiz preview. Forms still submit normally; this adds the
// designs' interactive behaviour on top.
(function () {
  "use strict";

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // Repeated inputs (objectives, outcomes, requirements) ---------------------

  document.querySelectorAll("[data-list-field]").forEach(function (field) {
    var rows = field.querySelector("[data-list-rows]");
    var template = rows.querySelector("[data-list-row]");
    var counter = rows.children.length;

    function wire(row) {
      row.querySelector("[data-list-remove]").addEventListener("click", function () {
        if (rows.children.length > 1) {
          row.remove();
        } else {
          row.querySelector("input").value = "";
        }
        var first = rows.querySelector("input");
        if (first) first.focus();
      });
    }

    rows.querySelectorAll("[data-list-row]").forEach(wire);
    field.querySelector("[data-list-add]").addEventListener("click", function () {
      if (rows.children.length >= 30) return;
      counter++;
      var row = template.cloneNode(true);
      var input = row.querySelector("input");
      var label = row.querySelector("label");
      input.value = "";
      input.id = input.name + "-new-" + counter;
      if (label) label.htmlFor = input.id;
      rows.appendChild(row);
      wire(row);
      input.focus();
    });
  });

  // Checkbox dropdown summary ("Programmes (optional)") -----------------------

  document.querySelectorAll("[data-dropdown-check]").forEach(function (dropdown) {
    var summary = dropdown.querySelector("[data-dropdown-summary]");
    var placeholder = summary.dataset.placeholder;
    function sync() {
      var names = Array.prototype.filter.call(dropdown.querySelectorAll("input:checked"), Boolean)
        .map(function (box) { return box.parentElement.textContent.trim(); });
      summary.textContent = names.length ? names.join(", ") : placeholder;
      summary.classList.toggle("is-placeholder", !names.length);
    }
    dropdown.addEventListener("change", sync);
    sync();
  });

  // Searchable pick lists ------------------------------------------------------

  document.querySelectorAll("[data-searchable-list]").forEach(function (list) {
    var search = list.querySelector("[data-list-search]");
    var items = list.querySelectorAll("[data-search-item]");
    var empty = list.querySelector("[data-search-empty]");
    if (!search) return;
    search.addEventListener("input", function () {
      var term = search.value.trim().toLowerCase();
      var shown = 0;
      items.forEach(function (item) {
        var match = !term || item.dataset.searchItem.indexOf(term) !== -1;
        item.hidden = !match;
        if (match) shown++;
      });
      if (empty) empty.hidden = shown !== 0;
    });
    // Enter in the search box shouldn't submit the wizard.
    search.addEventListener("keydown", function (event) {
      if (event.key === "Enter") event.preventDefault();
    });
  });

  // Programme pricing: package price or the sum of course prices --------------

  document.querySelectorAll("[data-package-pricing]").forEach(function (form) {
    var price = form.querySelector("[data-package-price]");
    var total = form.querySelector("[data-individual-price]");
    function sync() {
      var checked = form.querySelector("[data-package-choice]:checked");
      var value = checked ? checked.value : "";
      price.hidden = value !== "yes";
      total.hidden = value !== "no";
    }
    form.addEventListener("change", sync);
    sync();
  });

  // Lesson editor ("Create Document") ----------------------------------------

  document.querySelectorAll("[data-richtext-form]").forEach(function (form) {
    var editor = form.querySelector("[data-richtext]");
    var area = editor.querySelector("[data-editor-area]");
    var hidden = form.querySelector("input[name$='body']");
    var block = editor.querySelector("[data-editor-block]");
    var linkPanel = editor.querySelector("[data-editor-link-panel]");
    var linkUrl = editor.querySelector("[data-editor-link-url]");
    var savedRange = null;

    function exec(command, value) {
      area.focus();
      document.execCommand(command, false, value);
    }

    editor.querySelectorAll("[data-editor-command]").forEach(function (button) {
      button.addEventListener("mousedown", function (event) { event.preventDefault(); });
      button.addEventListener("click", function () { exec(button.dataset.editorCommand); });
    });
    block.addEventListener("change", function () {
      exec("formatBlock", "<" + block.value + ">");
    });
    editor.querySelector("[data-editor-link]").addEventListener("click", function () {
      var selection = window.getSelection();
      savedRange = selection.rangeCount ? selection.getRangeAt(0).cloneRange() : null;
      linkPanel.hidden = false;
      linkUrl.value = "https://";
      linkUrl.focus();
    });
    editor.querySelector("[data-editor-link-apply]").addEventListener("click", function () {
      var url = linkUrl.value.trim();
      linkPanel.hidden = true;
      if (!/^https?:\/\/\S+$/i.test(url) && !/^mailto:\S+$/i.test(url)) return;
      area.focus();
      if (savedRange) {
        var selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(savedRange);
      }
      document.execCommand("createLink", false, url);
    });
    editor.querySelector("[data-editor-link-cancel]").addEventListener("click", function () {
      linkPanel.hidden = true;
      area.focus();
    });
    linkUrl.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        editor.querySelector("[data-editor-link-apply]").click();
      }
    });
    // Paste as plain text; the server cleans the HTML anyway.
    area.addEventListener("paste", function (event) {
      var text = (event.clipboardData || window.clipboardData).getData("text/plain");
      if (text) {
        event.preventDefault();
        document.execCommand("insertText", false, text);
      }
    });
    form.addEventListener("submit", function () {
      hidden.value = area.innerHTML;
    });
  });

  // Video playback speed -------------------------------------------------------

  document.querySelectorAll("[data-player]").forEach(function (player) {
    var video = player.querySelector("[data-player-video]");
    var speed = player.querySelector("[data-player-speed]");
    speed.addEventListener("change", function () { video.playbackRate = Number(speed.value) || 1; });
  });

  // Quiz builder ---------------------------------------------------------------

  document.querySelectorAll("[data-quiz-builder]").forEach(function (form) {
    var list = form.querySelector("[data-question-list]");
    var emptyNote = form.querySelector("[data-question-empty]");
    var input = form.querySelector("[data-questions-input]");
    var template = document.getElementById("question-template");
    var dataNode = document.getElementById("quiz-data");
    var initial = [];
    try { initial = JSON.parse(dataNode.textContent) || []; } catch (e) { initial = []; }
    var keyCounter = 0;
    var letters = "ABCDEFGHIJ";

    function addOption(card, option) {
      var options = card.querySelector("[data-q-options]");
      if (options.children.length >= 10) return;
      var row = el("div", "option-row");
      var mark = document.createElement("input");
      mark.className = "radio-input";
      mark.setAttribute("data-option-correct", "");
      mark.checked = Boolean(option && option.correct);
      var text = el("textarea");
      text.rows = 1;
      text.maxLength = 2000;
      text.setAttribute("data-option-text", "");
      text.value = (option && option.text) || "";
      var remove = el("button", "icon-remove");
      remove.type = "button";
      remove.setAttribute("aria-label", "Remove option");
      remove.textContent = "✕";
      remove.addEventListener("click", function () { row.remove(); relabel(card); });
      row.appendChild(mark);
      row.appendChild(text);
      row.appendChild(remove);
      options.appendChild(row);
      relabel(card);
    }

    function relabel(card) {
      var multiple = card.querySelector("[data-q-multiple]").checked;
      var name = "correct-" + card.dataset.key;
      card.querySelectorAll(".option-row").forEach(function (row, index) {
        var mark = row.querySelector("[data-option-correct]");
        mark.type = multiple ? "checkbox" : "radio";
        mark.name = name;
        mark.className = multiple ? "checkbox-input" : "radio-input";
        mark.setAttribute("aria-label", "Option " + letters[index] + " is correct");
        row.querySelector("[data-option-text]").placeholder = "Option " + letters[index];
        row.querySelector("[data-option-text]").setAttribute("aria-label", "Option " + letters[index]);
      });
    }

    function addQuestion(data, focus) {
      var card = template.content.firstElementChild.cloneNode(true);
      keyCounter++;
      card.dataset.key = "q" + keyCounter;
      card.dataset.kind = data.kind;
      if (data.id) card.dataset.id = data.id;
      card.querySelector("[data-question-kind]").textContent = data.kind === "mcq" ? "Multiple choice" : "Theory";
      card.querySelector("[data-q-text]").value = data.text || "";
      card.querySelector("[data-q-marks]").value = data.marks || 1;
      card.querySelector("[data-q-explanation]").value = data.explanation || "";
      card.querySelector("[data-q-multiple]").checked = Boolean(data.allow_multiple);
      var ids = ["text", "marks", "explanation"];
      ids.forEach(function (part) {
        var field = card.querySelector("[data-q-" + part + "]");
        field.id = card.dataset.key + "-" + part;
        var label = field.closest("label");
        if (part === "marks") field.setAttribute("aria-label", "Marks");
        if (label && label.htmlFor === "") label.htmlFor = field.id;
      });

      var preview = card.querySelector("[data-q-image-preview]");
      var image = card.querySelector("[data-q-image]");
      var file = card.querySelector("[data-q-file]");
      var fileLabel = card.querySelector("[data-q-image-label]");
      file.name = "image_" + card.dataset.key;
      if (data.image_url) {
        image.src = data.image_url;
        preview.hidden = false;
        fileLabel.textContent = "Replace image";
      }
      file.addEventListener("change", function () {
        if (!file.files.length) return;
        card.dataset.removeImage = "";
        image.src = URL.createObjectURL(file.files[0]);
        preview.hidden = false;
        fileLabel.textContent = "Replace image";
      });
      card.querySelector("[data-q-image-remove]").addEventListener("click", function () {
        file.value = "";
        image.removeAttribute("src");
        preview.hidden = true;
        fileLabel.textContent = "Upload image";
        card.dataset.removeImage = "1";
      });

      if (data.kind === "mcq") {
        var options = data.options && data.options.length ? data.options : [{}, {}, {}, {}];
        options.forEach(function (option) { addOption(card, option); });
        card.querySelector("[data-q-add-option]").addEventListener("click", function () {
          addOption(card, {});
          var rows = card.querySelectorAll("[data-option-text]");
          rows[rows.length - 1].focus();
        });
        card.querySelector("[data-q-multiple]").addEventListener("change", function () { relabel(card); });
      } else {
        card.querySelector("[data-q-mcq]").remove();
      }

      card.querySelector("[data-q-remove]").addEventListener("click", function () {
        card.remove();
        refresh();
      });
      card.querySelector("[data-q-up]").addEventListener("click", function () {
        if (card.previousElementSibling) list.insertBefore(card, card.previousElementSibling);
        refresh();
      });
      card.querySelector("[data-q-down]").addEventListener("click", function () {
        if (card.nextElementSibling) list.insertBefore(card.nextElementSibling, card);
        refresh();
      });
      card.addEventListener("input", refresh);
      list.appendChild(card);
      refresh();
      if (focus) card.querySelector("[data-q-text]").focus();
    }

    function collect() {
      return Array.prototype.map.call(list.querySelectorAll("[data-question]"), function (card) {
        var item = {
          id: card.dataset.id ? Number(card.dataset.id) : null,
          kind: card.dataset.kind,
          text: card.querySelector("[data-q-text]").value,
          marks: Number(card.querySelector("[data-q-marks]").value) || 1,
          explanation: card.querySelector("[data-q-explanation]").value,
          allow_multiple: card.querySelector("[data-q-multiple]").checked,
          image_key: card.querySelector("[data-q-file]").files.length ? card.dataset.key : "",
          remove_image: card.dataset.removeImage === "1",
          options: [],
        };
        card.querySelectorAll(".option-row").forEach(function (row) {
          item.options.push({
            text: row.querySelector("[data-option-text]").value,
            correct: row.querySelector("[data-option-correct]").checked,
          });
        });
        return item;
      });
    }

    function refresh() {
      var cards = list.querySelectorAll("[data-question]");
      var mcq = 0, theory = 0, marks = 0;
      cards.forEach(function (card, index) {
        card.querySelector("[data-question-label]").textContent = "Question " + (index + 1);
        if (card.dataset.kind === "mcq") mcq++; else theory++;
        marks += Number(card.querySelector("[data-q-marks]").value) || 1;
        card.querySelector("[data-q-up]").hidden = index === 0;
        card.querySelector("[data-q-down]").hidden = index === cards.length - 1;
      });
      emptyNote.hidden = cards.length > 0;
      form.querySelector("[data-summary-mcq]").textContent = mcq;
      form.querySelector("[data-summary-theory]").textContent = theory;
      form.querySelector("[data-summary-marks]").textContent = marks;
    }

    form.querySelectorAll("[data-add-question]").forEach(function (button) {
      button.addEventListener("click", function () {
        addQuestion({ kind: button.dataset.addQuestion }, true);
      });
    });
    initial.forEach(function (question) { addQuestion(question, false); });
    refresh();

    // The footer buttons submit this form from outside it.
    form.addEventListener("submit", function () {
      input.value = JSON.stringify(collect());
    });
  });

  // Quiz preview -----------------------------------------------------------------

  document.querySelectorAll("[data-quiz-preview]").forEach(function (root) {
    var data;
    try { data = JSON.parse(document.getElementById("quiz-preview-data").textContent); } catch (e) { return; }
    var questions = data.questions.slice();
    if (data.shuffle) {
      for (var i = questions.length - 1; i > 0; i--) {
        var j = Math.floor(Math.random() * (i + 1));
        var swap = questions[i]; questions[i] = questions[j]; questions[j] = swap;
      }
    }
    var answers = questions.map(function () { return { picked: [], text: "" }; });
    var stage = root.querySelector("[data-quiz-stage]");
    var number = root.querySelector("[data-quiz-number]");
    var prev = root.querySelector("[data-quiz-prev]");
    var next = root.querySelector("[data-quiz-next]");
    var timer = root.querySelector("[data-quiz-timer]");
    var instructions = root.querySelector("[data-quiz-instructions]");
    var current = 0;
    var finished = false;
    var countdown = null;

    root.querySelector("[data-quiz-total]").textContent = questions.length;
    if (data.instructions) {
      instructions.textContent = data.instructions;
      instructions.hidden = false;
    }

    function render() {
      var question = questions[current];
      var answer = answers[current];
      stage.textContent = "";
      number.textContent = current + 1;
      var text = el("p", "quiz-question-text", question.text);
      stage.appendChild(text);
      if (question.image_url) {
        var image = el("img", "quiz-image");
        image.src = question.image_url;
        image.alt = "";
        stage.appendChild(image);
      }
      if (question.kind === "mcq") {
        var group = el("div", "quiz-options");
        group.setAttribute("role", question.allow_multiple ? "group" : "radiogroup");
        group.setAttribute("aria-label", "Answer options");
        question.options.forEach(function (option, index) {
          var label = el("label", "quiz-option");
          var box = document.createElement("input");
          box.type = question.allow_multiple ? "checkbox" : "radio";
          box.className = question.allow_multiple ? "checkbox-input" : "radio-input";
          box.name = "preview-answer";
          box.checked = answer.picked.indexOf(index) !== -1;
          box.disabled = finished;
          box.addEventListener("change", function () {
            if (question.allow_multiple) {
              answer.picked = Array.prototype.reduce.call(group.querySelectorAll("input"), function (acc, input, i) {
                if (input.checked) acc.push(i);
                return acc;
              }, []);
            } else {
              answer.picked = [index];
            }
          });
          if (finished) {
            if (option.correct) label.classList.add("is-correct");
            else if (box.checked) label.classList.add("is-wrong");
          }
          label.appendChild(box);
          label.appendChild(el("span", "", option.text));
          group.appendChild(label);
        });
        stage.appendChild(group);
      } else {
        var area = el("textarea", "quiz-theory");
        area.placeholder = "Learners type their answer here. Theory answers are marked by the instructor.";
        area.setAttribute("aria-label", "Answer");
        area.value = answer.text;
        area.disabled = finished;
        area.addEventListener("input", function () { answer.text = area.value; });
        stage.appendChild(area);
      }
      if (finished && question.explanation) stage.appendChild(el("p", "quiz-explanation", question.explanation));
      prev.hidden = current === 0;
      next.textContent = current === questions.length - 1 ? (finished ? "See score" : "Submit") : "Next Question";
    }

    function score() {
      var total = 0, earned = 0, theory = 0;
      questions.forEach(function (question, index) {
        if (question.kind !== "mcq") { theory += question.marks; return; }
        total += question.marks;
        var correct = question.options.reduce(function (acc, option, i) {
          if (option.correct) acc.push(i);
          return acc;
        }, []);
        var picked = answers[index].picked.slice().sort();
        if (picked.length === correct.length && picked.every(function (v, i) { return v === correct[i]; })) {
          earned += question.marks;
        }
      });
      return { total: total, earned: earned, theory: theory };
    }

    function showResult() {
      finished = true;
      if (countdown) clearInterval(countdown);
      var result = score();
      stage.textContent = "";
      var box = el("div", "quiz-result");
      var percent = result.total ? Math.round(result.earned / result.total * 100) : 0;
      var scoreLine = el("p", "quiz-result-score " + (percent >= data.pass_mark ? "is-pass" : "is-fail"), percent + "%");
      box.appendChild(scoreLine);
      box.appendChild(el("p", "", result.earned + " of " + result.total + " multiple-choice marks. Pass mark: " + data.pass_mark + "%."));
      if (result.theory) box.appendChild(el("p", "muted-text", result.theory + " theory mark(s) would be marked by the instructor."));
      var review = el("button", "button-outline-primary", "Review answers");
      review.type = "button";
      review.addEventListener("click", function () {
        current = 0;
        next.hidden = false;
        render();
      });
      var restart = el("button", "link-button", "Restart preview");
      restart.type = "button";
      restart.addEventListener("click", function () { window.location.reload(); });
      var actions = el("div", "quiz-result-actions");
      actions.appendChild(review);
      actions.appendChild(restart);
      box.appendChild(actions);
      stage.appendChild(box);
      prev.hidden = true;
      next.hidden = true;
      timer.hidden = true;
    }

    prev.addEventListener("click", function () {
      if (current > 0) { current--; render(); }
    });
    next.addEventListener("click", function () {
      if (current < questions.length - 1) { current++; render(); return; }
      showResult();
    });

    if (data.time_limit) {
      var remaining = data.time_limit * 60;
      timer.hidden = false;
      var tick = function () {
        var minutes = Math.floor(remaining / 60), seconds = remaining % 60;
        timer.textContent = (minutes < 10 ? "0" : "") + minutes + ":" + (seconds < 10 ? "0" : "") + seconds;
        timer.classList.toggle("is-low", remaining <= 60);
        if (remaining <= 0) { showResult(); return; }
        remaining--;
      };
      tick();
      countdown = setInterval(tick, 1000);
    }
    if (questions.length) render();
  });
})();
