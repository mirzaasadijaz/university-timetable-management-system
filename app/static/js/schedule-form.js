// Schedule entry form: dependent dropdowns and the live conflict check
// (POST /api/check-clash, SRS F-CDE-04). The server still validates on save.
(function () {
  'use strict';

  var form = document.getElementById('schedule-form');
  if (!form) return;

  // ---- Dependent dropdowns ---------------------------------------------
  // Option text arrives as "parent|label"; the parent part filters the list.
  var filters = {};

  function setupDependentDropdown(parentID, childID) {
    var parent = document.getElementById(parentID);
    var child = document.getElementById(childID);
    if (!parent || !child) return;

    var allOptions = Array.prototype.slice.call(child.options);
    allOptions.forEach(function (opt) {
      if (opt.text.indexOf('|') !== -1) {
        var parts = opt.text.split('|');
        opt.setAttribute('data-parent', parts[0]);
        opt.text = parts.slice(1).join('|');
      }
    });

    function filter() {
      var selectedVal = parent.value;
      var keep = child.value;
      child.innerHTML = '';
      var matchFound = false;
      allOptions.forEach(function (opt) {
        if (opt.getAttribute('data-parent') === selectedVal || !opt.value) {
          child.appendChild(opt);
          matchFound = true;
        }
      });
      if (!matchFound) {
        var none = document.createElement('option');
        none.text = '-- No options available --';
        none.value = '';
        child.appendChild(none);
      }
      if (keep && child.querySelector('option[value="' + keep + '"]')) child.value = keep;
    }

    parent.addEventListener('change', function () { filter(); scheduleCheck(); });
    filter();
    filters[childID] = { parent: parent, child: child, filter: filter, options: allOptions };
  }

  // Select a value in a dependent dropdown, switching its parent first.
  function selectDependent(childID, value) {
    var f = filters[childID];
    if (!f) return;
    var opt = f.options.filter(function (o) { return o.value === String(value); })[0];
    if (!opt) return;
    f.parent.value = opt.getAttribute('data-parent');
    f.filter();
    f.child.value = String(value);
  }

  // ---- Live conflict check ---------------------------------------------
  var panel = document.getElementById('live-check');
  var url = form.getAttribute('data-check-url');
  var entryId = form.getAttribute('data-entry-id');
  var csrfInput = form.querySelector('input[name="csrf_token"]');
  var fields = ['teacher_id', 'course_id', 'room_id', 'section_id', 'time_slot_id'];
  var timer = null;
  var seq = 0;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function show(node) {
    panel.innerHTML = '';
    if (node) panel.appendChild(node);
  }

  function render(data) {
    if (!data.complete) {
      show(el('p', 'small text-muted mb-0', data.message || ''));
      return;
    }
    var box;
    if (data.ok) {
      box = el('div', 'alert alert-success py-2 mb-0');
      box.setAttribute('data-state', 'ok');
      box.appendChild(el('i', 'bi bi-check-circle-fill me-2'));
      box.appendChild(document.createTextNode('No conflicts with the current schedule.'));
    } else {
      box = el('div', 'alert alert-danger py-2 mb-0');
      box.setAttribute('data-state', 'conflict');
      var h = el('div', 'fw-semibold mb-1');
      h.appendChild(el('i', 'bi bi-exclamation-triangle-fill me-2'));
      h.appendChild(document.createTextNode('This entry would conflict with the schedule:'));
      box.appendChild(h);
      var ul = el('ul', 'mb-1');
      data.errors.forEach(function (e) {
        var li = el('li');
        li.appendChild(el('strong', '', e.label + ': '));
        li.appendChild(document.createTextNode(e.message));
        ul.appendChild(li);
      });
      box.appendChild(ul);
      var sug = data.suggestions || {};
      if ((sug.slots && sug.slots.length) || (sug.rooms && sug.rooms.length)) {
        box.appendChild(renderSuggestions(sug));
      }
    }
    if (data.warnings && data.warnings.length) {
      var wrap = el('div');
      wrap.appendChild(box);
      var warn = el('div', 'alert alert-warning py-2 mt-2 mb-0');
      data.warnings.forEach(function (w) { warn.appendChild(el('div', '', w)); });
      wrap.appendChild(warn);
      show(wrap);
    } else {
      show(box);
    }
  }

  function renderSuggestions(sug) {
    var div = el('div', 'small mt-2');
    function group(title, items, onPick) {
      if (!items || !items.length) return;
      var row = el('div', 'mb-1');
      row.appendChild(el('span', 'me-1', title));
      items.forEach(function (it) {
        var b = el('button', 'btn btn-sm btn-outline-dark me-1 mb-1', it.label);
        b.type = 'button';
        b.addEventListener('click', function () { onPick(it); scheduleCheck(0); });
        row.appendChild(b);
      });
      div.appendChild(row);
    }
    group('Free time slots:', sug.slots, function (it) { selectDependent('time_slot_id', it.id); });
    group('Free rooms at this time:', sug.rooms, function (it) { selectDependent('room_id', it.id); });
    return div;
  }

  function check() {
    var body = {};
    var complete = true;
    fields.forEach(function (f) {
      var input = document.getElementById(f);
      body[f] = input ? input.value : '';
      if (!body[f]) complete = false;
    });
    if (!complete) {
      show(el('p', 'small text-muted mb-0',
        'Choose a teacher, course, section, room and time slot to check for conflicts.'));
      return;
    }
    if (entryId) body.entry_id = entryId;
    var mine = ++seq;
    show(el('p', 'small text-muted mb-0', 'Checking for conflicts…'));
    fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-CSRFToken': csrfInput ? csrfInput.value : ''
      },
      body: JSON.stringify(body)
    }).then(function (resp) {
      return resp.json().catch(function () { return { complete: false, message: '' }; });
    }).then(function (data) {
      if (mine === seq) render(data);
    }).catch(function () {
      if (mine === seq) {
        show(el('p', 'small text-muted mb-0',
          'Live check unavailable; the entry will be checked when you save.'));
      }
    });
  }

  function scheduleCheck(delay) {
    clearTimeout(timer);
    timer = setTimeout(check, delay === undefined ? 300 : delay);
  }

  setupDependentDropdown('day', 'time_slot_id');
  setupDependentDropdown('semester_filter', 'section_id');
  setupDependentDropdown('building', 'room_id');

  fields.forEach(function (f) {
    var input = document.getElementById(f);
    if (input) input.addEventListener('change', function () { scheduleCheck(); });
  });

  // Check straight away when editing, or after a rejected submit.
  scheduleCheck(0);
})();
