/* Browser-shell bridge (the packaged EXE) and no-op under pywebview. */
(function () {
  'use strict';
  if (window.pywebview && window.pywebview.api) return;
  var token = new URLSearchParams(location.search).get('token') || '';
  var methods = [
    'get_snapshot', 'open_login', 'import_cookie', 'refresh_courses',
    'start_task', 'pause_task', 'resume_task', 'stop_task',
    'clear_session', 'open_data_dir', 'open_external', 'app_version'
  ];
  var api = {};
  methods.forEach(function (name) {
    api[name] = async function () {
      var args = Array.prototype.slice.call(arguments);
      var res = await fetch('/api/' + name, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Liru-Token': token },
        body: JSON.stringify({ args: args }),
        cache: 'no-store'
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      var data = await res.json();
      if (data && data.__error) throw new Error(data.__error);
      return data && Object.prototype.hasOwnProperty.call(data, 'result') ? data.result : data;
    };
  });
  window.pywebview = { api: api };
})();
