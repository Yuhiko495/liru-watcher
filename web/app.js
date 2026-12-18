/* ==========================================================================
   砺儒云学习助手 · 前端控制器（无外部依赖，适配 pywebview）
   ========================================================================== */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const clamp = (n, lo = 0, hi = 100) => Math.max(lo, Math.min(hi, Number(n) || 0));
  const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => ESC_MAP[ch]);
  const pad2 = (n) => String(n).padStart(2, '0');
  const ACTIVE_STATUSES = new Set(['starting', 'running', 'paused', 'stopping', 'verifying']);
  const SELECTION_KEY = 'liru_selected_courses_v2';

  const icons = {
    play: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8.2 5.6c0-.8.9-1.3 1.6-.9l9.1 5.8c.7.4.7 1.4 0 1.8l-9.1 5.8c-.7.4-1.6-.1-1.6-.9V5.6Z"/></svg>',
    pause: '<svg class="btn-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="5" width="4" height="14" rx="1.2"/><rect x="14" y="5" width="4" height="14" rx="1.2"/></svg>',
    stop: '<svg class="btn-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2.2"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5.5 12.5l4.2 4.2L18.5 7.5"/></svg>',
    star: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.6c.7 5.1 3.5 7.9 8.6 8.6-5.1.7-7.9 3.5-8.6 8.6-.7-5.1-3.5-7.9-8.6-8.6 5.1-.7 7.9-3.5 8.6-8.6Z"/></svg>',
    arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h13M13 6l6 6-6 6"/></svg>',
    clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.6"/><path d="M12 7.6V12l3 1.9"/></svg>',
    resume: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 4.8v4.3h-4.3"/></svg>',
    monitor: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12h3.6l2.3-6 4.2 12 2.4-6H21"/></svg>',
    shield: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l7 2.8v5.4c0 4.3-2.8 7.7-7 9.3-4.2-1.6-7-5-7-9.3V5.8L12 3Z"/><path d="M9 12l2.1 2.1 4-4.2"/></svg>',
    alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.6l9.2 16H2.8L12 3.6Z"/><path d="M12 9.5v4.6M12 17.1v.2"/></svg>',
    info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.2M12 7.8v.2"/></svg>',
    x: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M7 7l10 10M17 7L7 17"/></svg>',
    warn: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.8l9 15.7H3L12 3.8Z"/><path d="M12 9.2v4.4M12 16.8v.2"/></svg>',
  };

  const S = {
    snapshot: null,
    view: 'dashboard',
    courseFilter: 'all',
    selected: new Set(),
    selectionInitialized: false,
    activeCourseId: null,
    videoFilter: 'all',
    search: '',
    logFilter: 'all',
    autoFollow: true,
    logsSignature: '',
    monitorHtml: '',
    coursesHtml: '',
    videosHtml: '',
    detailSignature: '',
    fetching: false,
    starting: false,
    importing: false,
    importOpen: false,
    confirm: null,
    lastRuntimeStatus: null,
    lastNotifiedTerminal: null,
    pollTimer: null,
  };

  const iconsFor = {
    info: icons.info,
    success: icons.check,
    warn: icons.alert,
    error: icons.warn,
  };

  // ----------------------------------------------------------------- utils
  function fmtPct(value) {
    const n = clamp(value);
    if (n >= 100) return '100';
    return Number.isInteger(n) ? String(n) : n.toFixed(1);
  }

  function fmtNumber(value, digits = 1) {
    const n = Number(value) || 0;
    if (n >= 100 || Number.isInteger(n)) return String(Math.round(n));
    return n.toFixed(digits);
  }

  function fmtClock(totalSeconds) {
    let s = Math.max(0, Math.floor(Number(totalSeconds) || 0));
    const h = Math.floor(s / 3600);
    s %= 3600;
    const m = Math.floor(s / 60);
    const sec = s % 60;
    return h > 0 ? `${h}:${pad2(m)}:${pad2(sec)}` : `${pad2(m)}:${pad2(sec)}`;
  }

  function fmtLong(totalSeconds) {
    const s = Math.max(0, Math.round(Number(totalSeconds) || 0));
    if (s < 60) return `${s} 秒`;
    const totalMin = Math.round(s / 60);
    if (totalMin < 60) return `${totalMin} 分钟`;
    const h = Math.floor(totalMin / 60);
    const m = totalMin % 60;
    return m ? `${h} 小时 ${m} 分钟` : `${h} 小时`;
  }

  function fmtShort(totalSeconds) {
    const s = Math.max(0, Math.round(Number(totalSeconds) || 0));
    if (s < 60) return `${s} 秒`;
    const min = Math.ceil(s / 60);
    if (min < 60) return `${min} 分钟`;
    const h = Math.floor(min / 60);
    const m = min % 60;
    return m ? `${h}h ${m}m` : `${h} 小时`;
  }

  function fmtDurationLong(totalSeconds) {
    const s = Number(totalSeconds) || 0;
    if (s <= 0) return '0 分钟';
    if (s >= 3600) return `${(s / 3600).toFixed(1)} 小时`;
    return `${Math.ceil(s / 60)} 分钟`;
  }

  function toneFor(course) {
    const id = Math.abs(Number(course.id) || 0);
    return `tone-${id % 8}`;
  }

  function initialOf(course) {
    const cleaned = String(course.fullname || '课程')
      .replace(/^[\s0-9.\-_（）()【】\[\]《》]+/u, '')
      .trim();
    return Array.from(cleaned)[0] || '课';
  }

  function setHTML(el, html) {
    if (!el) return false;
    if (el.__liruHtml === html) return false;
    el.innerHTML = html;
    el.__liruHtml = html;
    return true;
  }

  function toast(message, type = 'info', duration = 3600) {
    const root = $('toastRoot');
    if (!root || !message) return;
    const node = document.createElement('div');
    node.className = `toast toast-${type}`;
    node.setAttribute('role', type === 'error' ? 'alert' : 'status');
    node.innerHTML = `<span class="toast-icon">${iconsFor[type] || icons.info}</span><div class="toast-content"></div><button class="toast-close" type="button" aria-label="关闭提示">${icons.x}</button>`;
    node.querySelector('.toast-content').textContent = String(message);
    const remove = () => {
      if (node.classList.contains('is-leaving')) return;
      node.classList.add('is-leaving');
      setTimeout(() => node.remove(), 240);
    };
    node.querySelector('.toast-close').addEventListener('click', remove);
    root.appendChild(node);
    setTimeout(remove, duration);
  }

  async function apiCall(name, ...args) {
    try {
      const api = window.pywebview && window.pywebview.api;
      if (!api || typeof api[name] !== 'function') throw new Error('应用后端连接尚未就绪');
      const result = await api[name](...args);
      return result && typeof result === 'object' ? result : { ok: true, message: result };
    } catch (err) {
      return { ok: false, message: String((err && err.message) || err) };
    }
  }

  // --------------------------------------------------------------- selection
  function persistSelection() {
    try {
      localStorage.setItem(SELECTION_KEY, JSON.stringify(Array.from(S.selected)));
    } catch (_) { /* storage unavailable: selection still works for this session */ }
  }

  function initSelection(s) {
    if (S.selectionInitialized) return;
    const courses = s.catalog.courses || [];
    if (!courses.length) return;
    const videoCourses = courses.filter((c) => c.has_videos);
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(SELECTION_KEY) || 'null'); } catch (_) { saved = null; }
    S.selected = new Set();
    if (Array.isArray(saved)) {
      const valid = new Set(videoCourses.map((c) => Number(c.id)));
      for (const id of saved) if (valid.has(Number(id))) S.selected.add(Number(id));
    } else {
      for (const c of videoCourses) {
        if (Number(c.completed_count) < Number(c.video_count)) S.selected.add(Number(c.id));
      }
    }
    S.selectionInitialized = true;
  }

  function selectionStats(s) {
    const courses = (s.catalog.courses || []).filter((c) => c.has_videos && S.selected.has(Number(c.id)));
    let total = 0, done = 0, target = 0, watched = 0, eta = 0;
    for (const c of courses) {
      total += Number(c.video_count) || 0;
      done += Number(c.completed_count) || 0;
      for (const v of c.videos || []) {
        const t = Number(v.target_seconds) || Math.ceil(Number(v.duration) || 0) + 1;
        target += t;
        if (v.done) watched += t;
        else {
          const w = Math.min(t, Number(v.watched) || 0);
          watched += w;
          eta = Math.max(eta, Math.max(0, t - w));
        }
      }
    }
    return { courses, count: courses.length, total, done, pending: Math.max(0, total - done), target, watched, eta };
  }

  // ------------------------------------------------------------------ chrome
  function renderChrome(s) {
    const app = s.app || {};
    $('versionPill').textContent = `v${app.version || '2.0.0'}`;
    const auth = s.auth || {};
    $('userId').textContent = auth.authenticated && auth.user_id ? `用户 ID ${auth.user_id}` : '未连接砺儒云';
    $('navVideoCount').hidden = !(Number(s.catalog.video_courses) > 0);
    $('navVideoCount').textContent = String(s.catalog.video_courses || 0);
    $('navLogDot').hidden = !(s.runtime && ACTIVE_STATUSES.has(s.runtime.status));
    document.querySelectorAll('.nav-item[data-view]').forEach((btn) => {
      const active = btn.dataset.view === S.view;
      btn.classList.toggle('is-active', active);
      if (active) btn.setAttribute('aria-current', 'page'); else btn.removeAttribute('aria-current');
    });
    const hour = new Date().getHours();
    const greeting = hour < 6 ? '夜深了' : hour < 12 ? '上午好' : hour < 14 ? '中午好' : hour < 18 ? '下午好' : '晚上好';
    const course = currentCourse(s);
    if (S.view === 'dashboard') {
      $('pageTitle').textContent = '学习面板';
      $('pageSubtitle').textContent = `${greeting} · 今日学习概览，每一分钟都算数`;
    } else if (S.view === 'detail') {
      $('pageTitle').textContent = '视频明细';
      $('pageSubtitle').textContent = course ? `${course.fullname} · 每个视频的实时观看进度` : '查看课程内每个视频的观看进度';
    } else {
      $('pageTitle').textContent = '运行日志';
      $('pageSubtitle').textContent = '任务推进、校验与异常，每一次运行都有迹可循';
    }
    const active = ACTIVE_STATUSES.has(s.runtime.status);
    const scanning = Boolean(s.scan && s.scan.active);
    $('refreshBtn').disabled = scanning || active;
    $('refreshBtn').classList.toggle('is-loading', scanning);
    $('refreshLabel').textContent = scanning ? '刷新中…' : '刷新课程';
    $('clearSessionBtn').disabled = active;
    renderScan(s);
  }

  function renderScan(s) {
    const scan = s.scan || {};
    const strip = $('scanStrip');
    strip.hidden = !scan.active;
    strip.classList.toggle('is-indeterminate', scan.active && !(Number(scan.files_total) > 0 || Number(scan.total) > 0));
    if (!scan.active) return;
    $('scanMessage').textContent = scan.message || '正在扫描课程…';
    let pct = 0;
    if (Number(scan.files_total) > 0) pct = Math.round((Number(scan.files_done) || 0) * 100 / Number(scan.files_total));
    else if (Number(scan.total) > 0) pct = Math.round((Number(scan.done) || 0) * 100 / Number(scan.total));
    $('scanPercent').hidden = false;
    $('scanPercent').textContent = `${clamp(pct)}%`;
    $('scanBarFill').style.width = `${clamp(pct)}%`;
  }

  // --------------------------------------------------------------- dashboard
  function renderHero(s) {
    const c = s.catalog;
    const pct = clamp(Number(c.overall_percent) || 0);
    $('heroPercent').textContent = fmtNumber(pct);
    $('heroDesc').textContent = c.total_videos > 0
      ? `已完成 ${c.completed_videos} / ${c.total_videos} 个视频 · ${c.video_courses} 门课程含视频`
      : (s.scan && s.scan.active ? '正在同步你的课程与视频资源…' : '暂无视频数据，点击「刷新课程」开始');
    $('metricAllCourses').textContent = String(c.total_courses || 0);
    $('metricVideoCourses').textContent = String(c.video_courses || 0);
    $('metricPendingVideos').textContent = String(c.remaining_videos || 0);
    const ring = $('heroRingFill');
    const circumference = 2 * Math.PI * 40;
    ring.style.strokeDasharray = `${circumference}`;
    ring.style.strokeDashoffset = `${circumference * (1 - pct / 100)}`;
    const st = selectionStats(s);
    $('courseCaption').textContent = st.count > 0
      ? `已选 ${st.count} 门课程 · 待完成 ${st.pending} 个视频`
      : '勾选课程，在右侧开启后台学习';
  }

  function skeletonHtml() {
    let cards = '';
    for (let i = 0; i < 3; i += 1) {
      cards += `<div class="skeleton-card"><span class="skeleton-block sk-check"></span><span class="skeleton-block sk-cover"></span><div class="sk-lines"><span class="skeleton-block sk-line-a"></span><span class="skeleton-block sk-line-b"></span><span class="skeleton-block sk-line-c"></span></div></div>`;
    }
    return `${cards}<div class="skeleton-note"><span class="mini-spinner" aria-hidden="true"></span><span>${esc((S.snapshot && S.snapshot.scan && S.snapshot.scan.message) || '正在同步你的课程…')}</span></div>`;
  }

  function emptyCoursesHtml(s) {
    return `<div class="empty-state">
      <div class="empty-illustration" aria-hidden="true"><svg viewBox="0 0 170 118" fill="none">
        <ellipse cx="86" cy="105" rx="55" ry="7" fill="#e9f1f7"/>
        <rect x="34" y="24" width="93" height="68" rx="16" fill="#fff" stroke="#cfe1ee" stroke-width="2"/>
        <path d="M34 43h93" stroke="#e0ebf4" stroke-width="2"/><circle cx="47" cy="34" r="2.3" fill="#75c9d1"/><circle cx="55" cy="34" r="2.3" fill="#f3b35d"/>
        <rect x="47" y="54" width="37" height="8" rx="4" fill="#d8e8f3"/><rect x="47" y="68" width="54" height="6" rx="3" fill="#e8f1f7"/>
        <circle cx="119" cy="83" r="23" fill="#effbfb" stroke="#8dd7d8" stroke-width="2"/><path d="M119 71v24M107 83h24" stroke="#2aa6ae" stroke-width="3" stroke-linecap="round"/>
        <path d="M136 37l3.6 8.3 8.4 1.1-6.1 5.8 1.5 8.3-7.4-4.1-7.4 4.1 1.5-8.3-6.1-5.8 8.4-1.1z" fill="#ffd584"/>
      </svg></div>
      <h3>还没有可展示的课程</h3>
      <p>${esc(s.auth.authenticated ? '点击「刷新课程」重新同步你的砺儒云课程名单与视频资源。' : '登录后将自动同步你的课程与视频资源。')}</p>
      ${s.auth.authenticated && !(s.scan && s.scan.active) ? '<button class="btn btn-primary btn-sm" type="button" data-action="refresh">刷新课程</button>' : ''}
    </div>`;
  }

  function renderCourses(s) {
    const courses = s.catalog.courses || [];
    const scanning = Boolean(s.scan && s.scan.active);
    $('courseAllCount').textContent = String(courses.length);
    $('courseVideoCount').textContent = String(courses.filter((c) => c.has_videos).length);
    document.querySelectorAll('#courseFilters .filter-pill').forEach((btn) => {
      const active = btn.dataset.courseFilter === S.courseFilter;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    if (!courses.length) {
      setHTML($('courseList'), scanning ? skeletonHtml() : emptyCoursesHtml(s));
      return;
    }
    let shown = courses.filter((c) => S.courseFilter === 'all' || c.has_videos);
    if (!shown.length) {
      setHTML($('courseList'), `<div class="course-filter-empty"><strong>暂无含视频的课程</strong><span>当前账号的已选课程中还没有发现可学习的视频资源，可以切换到「全部」查看所有课程。</span><button class="btn btn-soft btn-sm" type="button" data-course-filter="all">查看全部课程</button></div>`);
      return;
    }
    let html = '';
    for (const c of shown) {
      const hasVideos = Boolean(c.has_videos);
      const selected = hasVideos && S.selected.has(Number(c.id));
      const complete = hasVideos && Number(c.completed_count) >= Number(c.video_count) && Number(c.video_count) > 0;
      const tone = toneFor(c);
      const classes = ['course-card'];
      if (selected) classes.push('is-selected');
      if (!hasVideos) classes.push('is-disabled');
      if (complete) classes.push('is-complete');
      const videoCount = Number(c.video_count) || 0;
      const doneCount = Number(c.completed_count) || 0;
      const pct = hasVideos
        ? clamp(c.target_seconds > 0 ? (Number(c.watched_capped) || 0) * 100 / Number(c.target_seconds) : doneCount * 100 / Math.max(1, videoCount))
        : 0;
      const meta = hasVideos
        ? `${videoCount} 个视频 · ${c.scanned === false ? '扫描未完成' : fmtDurationLong(c.duration)}`
        : (c.scan_error ? '视频扫描未完成，可稍后刷新' : '暂无视频资源');
      const progress = hasVideos
        ? `<div class="course-progress-line"><span><b>${doneCount}</b> / ${videoCount} 已完成</span><span class="meta-dot" aria-hidden="true"></span><span>${fmtPct(pct)}%</span></div><div class="course-progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(pct)}" aria-label="${esc(c.fullname)} 视频进度"><span style="width:${pct}%"></span></div>`
        : `<div class="course-empty-line">${c.scanned === false ? '未能读取章节结构，可稍后刷新重试' : '暂无视频资源'}</div>`;
      const action = hasVideos
        ? `<button class="detail-link" type="button" data-action="open-course" data-course-id="${Number(c.id)}" aria-label="查看 ${esc(c.fullname)} 的视频明细">明细${icons.arrow}</button>`
        : `<span class="detail-link is-muted">暂无视频</span>`;
      html += `<article class="${classes.join(' ')}" data-course-id="${Number(c.id)}">
        <label class="course-check" title="${hasVideos ? (selected ? '取消选择' : '选择课程') : '该课程暂无视频'}">
          <input type="checkbox" data-course-select="${Number(c.id)}" ${selected ? 'checked' : ''} ${hasVideos ? '' : 'disabled'} aria-label="选择课程：${esc(c.fullname)}">
          <span class="check-box">${icons.check}</span>
        </label>
        <div class="course-cover ${tone}" aria-hidden="true"><span>${esc(initialOf(c))}</span></div>
        <div class="course-main">
          <div class="course-title-row"><h3 class="course-title" title="${esc(c.fullname)}">${esc(c.fullname)}</h3></div>
          <div class="course-meta">
            <span class="category-pill">${esc(c.category || '课程')}</span>
            <span class="meta-dot" aria-hidden="true"></span>
            <span class="course-meta-text">${esc(meta)}</span>
          </div>
          ${progress}
        </div>
        ${action}
      </article>`;
    }
    setHTML($('courseList'), html);
  }

  // ---------------------------------------------------------------- monitor
  function statusMeta(status) {
    switch (status) {
      case 'starting': return { tone: 'running', pill: '正在准备', sub: '正在建立后台任务…', card: 'running' };
      case 'running': return { tone: 'running', pill: '后台学习中', sub: '后台静默推进中 · 实时刷新', card: 'running' };
      case 'verifying': return { tone: 'running', pill: '正在核验', sub: '逐页确认服务端观看状态…', card: 'running' };
      case 'paused': return { tone: 'paused', pill: '已暂停', sub: '进度已保留 · 随时可以继续', card: 'paused' };
      case 'stopping': return { tone: 'paused', pill: '正在停止', sub: '正在安全保存进度…', card: 'paused' };
      case 'completed': return { tone: 'done', pill: '全部完成', sub: '本轮任务已通过服务端核验', card: 'completed' };
      case 'partial': return { tone: 'paused', pill: '部分未完成', sub: '仍有视频待完成，可再次开始', card: 'paused' };
      case 'cancelled': return { tone: 'idle', pill: '已停止', sub: '已保存当前服务端进度', card: 'idle' };
      case 'error': return { tone: 'error', pill: '出现错误', sub: '任务中断，详情见下方说明', card: 'error' };
      case 'auth_required': return { tone: 'error', pill: '需要登录', sub: '登录会话已过期', card: 'error' };
      default: return { tone: 'idle', pill: '待命中', sub: '静候开始 · 实时同步已就绪', card: 'idle' };
    }
  }

  function recentLogsHtml(s) {
    const logs = (s.logs || []).slice(-4);
    let rows = '';
    if (!logs.length) rows = '<div class="recent-empty">运行后这里会显示最新动态。</div>';
    else {
      for (const item of logs) {
        rows += `<div class="recent-log-row level-${esc(item.level)}"><span class="recent-log-time">${esc(item.time)}</span><span class="recent-log-dot" aria-hidden="true"></span><span class="recent-log-msg" title="${esc(item.message)}">${esc(item.message)}</span></div>`;
      }
    }
    return `<div class="monitor-recent"><div class="monitor-recent-head"><h3>实时动态</h3><button type="button" data-action="open-logs">查看全部日志 →</button></div><div class="recent-log-list">${rows}</div></div>`;
  }

  function idleMonitorHtml(s, st) {
    const rt = s.runtime;
    const allDone = st.count > 0 && st.pending === 0;
    const canStart = Boolean(s.auth.authenticated) && !(s.scan && s.scan.active) && !ACTIVE_STATUSES.has(rt.status) && st.count > 0 && st.pending > 0 && st.total > 0;
    let title = '准备就绪，开始后台学习';
    let desc = '应用会以学习节流策略在后台静默推进所选视频，无需保持页面播放。';
    if (allDone) { title = '所选课程已全部完成'; desc = '你勾选的课程中已经没有待完成的视频，可以继续选择其他含视频课程。'; }
    else if (!st.count) { title = '先选择含视频的课程'; desc = '在左侧勾选想要学习的课程，应用会在后台逐个推进视频进度，无需保持页面播放。'; }
    else if (rt.status === 'cancelled') { title = '任务已停止，可随时继续'; desc = rt.message || '已完成的服务端进度会保留，再次开始会从当前进度续跑。'; }
    else if (rt.status === 'completed' && !allDone) { title = '准备就绪，开始新一轮学习'; desc = '已检测到新的待完成视频，点击下方按钮继续。'; }
    const summary = st.count
      ? `已选 ${st.count} 门课程 · 待完成 ${st.pending} 个视频${st.pending > 0 && st.eta > 0 ? ` · 最长约 ${fmtShort(st.eta)}` : ''}`
      : '请勾选左侧含视频的课程';
    const button = allDone ? '' : `<button class="btn btn-primary btn-start" type="button" data-action="start" ${canStart && !S.starting ? '' : 'disabled'}>${S.starting ? '<span class="btn-spinner" aria-hidden="true"></span>' : icons.play}<span>${S.starting ? '正在启动…' : '开始后台学习'}</span></button>`;
    const doneMini = allDone ? `<div class="idle-done-mini">${icons.check}<span>所选课程的视频已全部完成</span></div>` : '';
    return `<div class="monitor-state" style="animation:none">
      <div class="idle-state">
        <div class="idle-visual"><div class="idle-visual-inner">${icons.play}</div><span class="idle-spark s1">${icons.star}</span><span class="idle-spark s2">${icons.star}</span></div>
        <h3 class="idle-title">${esc(title)}</h3>
        <p class="idle-desc">${esc(desc)}</p>
        ${button}${doneMini}
        <p class="idle-summary">${esc(summary)}</p>
        <div class="idle-feature-row">
          <div class="idle-feature">${icons.shield}<span>后台静默运行</span></div>
          <div class="idle-feature">${icons.resume}<span>断点自动续跑</span></div>
          <div class="idle-feature">${icons.monitor}<span>实时进度监控</span></div>
        </div>
      </div>
      ${recentLogsHtml(s)}
    </div>`;
  }

  function runningMonitorHtml(s) {
    const rt = s.runtime;
    const status = rt.status;
    const pct = clamp(rt.percent);
    const items = Object.values(rt.items || {});
    const pending = items.filter((v) => !v.done);
    const watchedRaw = items.reduce((sum, v) => {
      const t = Number(v.target_seconds) || 1;
      return sum + (v.done ? t : Math.min(t, Number(v.server_total) || 0));
    }, 0);
    const sorted = pending.slice().sort((a, b) => {
      if (Number(a.cmid) === Number(rt.focus_cmid)) return -1;
      if (Number(b.cmid) === Number(rt.focus_cmid)) return 1;
      return (Number(b.progress) || 0) - (Number(a.progress) || 0);
    }).slice(0, 6);
    let focus = '';
    if (sorted.length) {
      focus += `<div class="focus-section"><div class="focus-head"><h3><span>正在推进</span><span class="focus-count">${pending.length}</span></h3><span class="focus-note">${status === 'paused' ? '已暂停刷新' : '每 0.5 秒实时刷新'}</span></div><div class="focus-list">`;
      for (const v of sorted) {
        const fp = clamp(v.progress);
        const isFocus = Number(v.cmid) === Number(rt.focus_cmid);
        focus += `<div class="focus-item ${isFocus ? 'is-focus' : ''}"><div class="focus-top"><div class="focus-title-wrap"><span class="focus-dot" aria-hidden="true"></span><span class="focus-title" title="${esc(v.title)} · ${esc(v.course_title || '')}">${esc(v.title)}</span></div><span class="focus-pct">${fmtPct(fp)}%</span></div><div class="focus-bar"><span style="width:${fp}%"></span></div></div>`;
      }
      focus += '</div></div>';
    }
    let actions = '';
    if (status === 'running') {
      actions = `<button class="btn btn-soft" type="button" data-action="pause">${icons.pause}<span>暂停</span></button><button class="btn btn-danger-ghost" type="button" data-action="stop">${icons.stop}<span>停止</span></button>`;
    } else if (status === 'paused') {
      actions = `<button class="btn btn-soft" type="button" data-action="resume">${icons.play}<span>继续学习</span></button><button class="btn btn-danger-ghost" type="button" data-action="stop">${icons.stop}<span>停止</span></button>`;
    }
    const transitional = status === 'starting' || status === 'stopping' || status === 'verifying';
    const caption = status === 'paused' ? '已暂停 · 进度保留' : status === 'verifying' ? '正在核验结果' : status === 'starting' ? '正在启动' : status === 'stopping' ? '正在停止' : '后台静默推进中';
    return `<div class="monitor-state" style="animation:none">
      <div class="run-progress-head"><div class="run-percent"><strong>${fmtNumber(rt.percent)}</strong><span>%</span></div><div class="run-caption"><span class="run-caption-label">按目标时长</span><span class="run-caption-state"><i></i>${esc(caption)}</span></div></div>
      <div class="run-progress-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(pct)}"><span class="run-progress-fill" style="width:${pct}%"></span></div>
      <div class="run-meta-row"><span>已完成 <strong>${rt.completed}</strong> / ${rt.total} 个视频</span><span class="run-watched">已累计 <strong>${fmtClock(watchedRaw)}</strong></span></div>
      ${status !== 'running' ? `<div class="run-transition">${transitional ? '<span class="mini-spinner" aria-hidden="true"></span>' : ''}<span>${esc(rt.message || caption)}</span></div>` : ''}
      <div class="run-tiles"><div class="run-tile"><span class="run-tile-label">有效上报</span><span class="run-tile-value">${rt.accepted_reports || 0}<small>次</small></span></div><div class="run-tile"><span class="run-tile-label">预计还需</span><span class="run-tile-value">${rt.eta_seconds > 0 ? fmtShort(rt.eta_seconds) : '即将完成'}</span></div><div class="run-tile"><span class="run-tile-label">本轮已用</span><span class="run-tile-value">${fmtShort(rt.elapsed_seconds)}</span></div></div>
      ${actions ? `<div class="run-actions">${actions}</div>` : ''}
      ${focus}
      ${recentLogsHtml(s)}
    </div>`;
  }

  function completedMonitorHtml(s) {
    const rt = s.runtime;
    return `<div class="monitor-state" style="animation:none">
      <div class="completion-state">
        <div class="completion-icon">${icons.check}<span class="confetti c1"></span><span class="confetti c2"></span><span class="confetti c3"></span><span class="confetti c4"></span></div>
        <h3 class="completion-title">本轮视频学习全部完成</h3>
        <p class="completion-message">${esc(rt.message || '全部视频均已完成并通过服务端核验。')}</p>
        <div class="completion-stats"><div class="completion-stat"><span>完成视频</span><strong>${rt.completed} / ${rt.total} 个</strong></div><div class="completion-stat"><span>本轮用时</span><strong>${fmtLong(rt.elapsed_seconds)}</strong></div></div>
        <div class="completion-foot"><p class="completion-next">进度已保存至砺儒云，可随时刷新课程复核。章节小测与课程总评不受本助手影响。</p></div>
      </div>
      ${recentLogsHtml(s)}
    </div>`;
  }

  function errorMonitorHtml(s) {
    const rt = s.runtime;
    const authOk = Boolean(s.auth.authenticated);
    const canRetry = authOk && !(s.scan && s.scan.active) && !ACTIVE_STATUSES.has(rt.status) && !S.starting;
    return `<div class="monitor-state" style="animation:none">
      <div class="state-message">
        <div class="state-icon tone-amber">${rt.status === 'partial' ? icons.clock : icons.warn}</div>
        <h3 class="state-title">${rt.status === 'partial' ? '部分视频尚未完成' : rt.status === 'auth_required' ? '登录会话已失效' : '任务遇到问题'}</h3>
        <p class="state-text">${esc(rt.message || '请稍后重试。')}</p>
        ${rt.status === 'error' && rt.accepted_reports ? `<div class="state-stats"><div><span>已完成</span><strong>${rt.completed} / ${rt.total}</strong></div><div><span>有效上报</span><strong>${rt.accepted_reports} 次</strong></div></div>` : ''}
        ${canRetry && rt.status === 'partial' ? `<div class="state-actions"><button class="btn btn-primary" type="button" data-action="start" ${S.starting ? 'disabled' : ''}>${S.starting ? '<span class="btn-spinner"></span>' : icons.play}<span>${S.starting ? '正在启动…' : '再次开始续跑'}</span></button></div>` : ''}
        <p class="state-hint">${rt.status === 'auth_required' ? '请重新登录后刷新课程，再继续未完成的任务。' : '已完成的服务端进度不会丢失。'}</p>
      </div>
      ${recentLogsHtml(s)}
    </div>`;
  }

  function renderMonitor(s) {
    const rt = s.runtime || { status: 'idle', items: {} };
    const meta = statusMeta(rt.status);
    $('monitorCard').dataset.status = meta.card;
    $('monitorPill').className = `status-pill tone-${meta.tone}`;
    $('monitorPillText').textContent = meta.pill;
    $('monitorSub').textContent = meta.sub;
    const st = selectionStats(s);
    let html;
    if (rt.status === 'completed' && st.count > 0 && st.pending === 0) html = completedMonitorHtml(s);
    else if (rt.status === 'partial' || rt.status === 'error' || rt.status === 'auth_required') html = errorMonitorHtml(s);
    else if (ACTIVE_STATUSES.has(rt.status) && Number(rt.total) > 0) html = runningMonitorHtml(s);
    else html = idleMonitorHtml(s, st);
    if (S.monitorHtml !== html) {
      $('monitorBody').innerHTML = html;
      S.monitorHtml = html;
    }
  }

  // ------------------------------------------------------------------ detail
  function currentCourse(s) {
    const list = (s.catalog.courses || []).filter((c) => c.has_videos);
    if (!list.length) return null;
    let c = list.find((x) => Number(x.id) === Number(S.activeCourseId));
    if (!c) {
      c = list.find((x) => Number(x.completed_count) < Number(x.video_count)) || list[0];
      S.activeCourseId = Number(c.id);
    }
    return c;
  }

  function videoPresentation(v, rt, hasRuntime) {
    const status = rt.status;
    const active = ACTIVE_STATUSES.has(status);
    const item = hasRuntime && rt.items ? rt.items[String(v.cmid)] : null;
    if (v.done) return { cls: 'is-completed', chip: 'is-done', label: '已完成', running: false };
    const p = Number(v.progress) || 0;
    if (item && active) {
      const accepted = Number(item.accepted_reports) > 0 || p > 0.05;
      if (accepted) {
        const paused = status === 'paused' || status === 'stopping';
        return { cls: 'is-running', chip: paused ? 'is-paused' : 'is-running', label: paused ? '已暂停' : '推进中', running: !paused };
      }
      return { cls: '', chip: 'is-queued', label: '排队中', running: false };
    }
    if (active && status !== 'paused') return { cls: '', chip: 'is-queued', label: '排队中', running: false };
    if (p > 0) return { cls: 'is-running', chip: 'is-progress', label: '进行中', running: false };
    return { cls: '', chip: 'is-pending', label: '待完成', running: false };
  }

  function renderDetail(s) {
    const course = currentCourse(s);
    const empty = $('detailEmpty');
    const inner = $('detailInner');
    if (!course) {
      empty.hidden = false;
      inner.hidden = true;
      setHTML($('detailChips'), '');
      return;
    }
    empty.hidden = true;
    inner.hidden = false;
    const allVideoCourses = (s.catalog.courses || []).filter((c) => c.has_videos);
    const chips = allVideoCourses.map((c) => `<button class="course-chip ${Number(c.id) === Number(course.id) ? 'is-active' : ''}" type="button" data-action="select-course-chip" data-course-id="${Number(c.id)}" aria-pressed="${Number(c.id) === Number(course.id) ? 'true' : 'false'}"><span class="chip-dot" aria-hidden="true"></span><span class="chip-name">${esc(c.fullname)}</span><span class="chip-count">${Number(c.completed_count) || 0}/${Number(c.video_count) || 0}</span></button>`).join('');
    setHTML($('detailChips'), chips);
    const videos = course.videos || [];
    const rt = s.runtime || { status: 'idle', items: {} };
    const pct = clamp(course.target_seconds > 0 ? (Number(course.watched_capped) || 0) * 100 / Number(course.target_seconds) : 0);
    const sections = new Set(videos.map((v) => v.section_title).filter(Boolean));
    $('detailCover').className = `detail-cover ${toneFor(course)}`;
    $('detailCoverChar').textContent = initialOf(course);
    $('detailCategory').textContent = course.category || '课程';
    $('detailMetaText').textContent = `共 ${videos.length} 个视频${sections.size ? ` · ${sections.size} 个小节` : ''}`;
    $('detailTitle').textContent = course.fullname;
    $('detailCompletedText').textContent = `已完成 ${Number(course.completed_count) || 0} / ${videos.length} 个视频`;
    $('detailDurationText').textContent = `总时长 ${fmtDurationLong(course.duration)}`;
    $('detailProgressFill').style.width = `${pct}%`;
    $('detailPercent').textContent = fmtNumber(pct);
    // Tabs and search
    const query = S.search.trim().toLowerCase();
    const counts = { all: videos.length, active: 0, pending: 0, completed: 0 };
    const computed = videos.map((v) => {
      const item = rt.items ? rt.items[String(v.cmid)] : null;
      const live = Boolean(item && ACTIVE_STATUSES.has(rt.status));
      let bucket = 'pending';
      if (v.done) bucket = 'completed';
      else if (live ? (Number(item.accepted_reports) > 0 || Number(v.progress) > 0.05 || Number(rt.focus_cmid) === Number(v.cmid)) : (Number(v.progress) > 0.05)) bucket = 'active';
      counts[bucket] += 1;
      return { v, bucket };
    });
    for (const key of ['all', 'active', 'pending', 'completed']) {
      const span = $('videoTabs').querySelector(`[data-count="${key}"]`);
      if (span) span.textContent = String(counts[key]);
      const btn = $('videoTabs').querySelector(`[data-video-filter="${key}"]`);
      if (btn) {
        btn.classList.toggle('is-active', S.videoFilter === key);
        btn.setAttribute('aria-pressed', S.videoFilter === key ? 'true' : 'false');
      }
    }
    let filtered = computed.filter(({ v, bucket }) => (S.videoFilter === 'all' || bucket === S.videoFilter) && (!query || String(v.title).toLowerCase().includes(query)));
    $('searchClear').hidden = !S.search;
    let rows = '';
    filtered.forEach(({ v }, idx) => {
      const item = rt.items ? rt.items[String(v.cmid)] : null;
      const done = Boolean(v.done);
      const livePct = item && ACTIVE_STATUSES.has(rt.status) ? clamp(item.progress) : clamp(v.progress);
      const shownPct = done ? 100 : livePct;
      const watched = item && ACTIVE_STATUSES.has(rt.status) ? Number(item.server_total) || 0 : Number(v.watched) || 0;
      const pres = videoPresentation(v, rt, Boolean(item));
      const classes = ['video-row'];
      if (pres.cls) classes.push(pres.cls);
      if (Number(rt.focus_cmid) === Number(v.cmid) && ACTIVE_STATUSES.has(rt.status) && rt.status !== 'paused') classes.push('is-running');
      rows += `<div class="${classes.join(' ')}" role="row" data-cmid="${Number(v.cmid)}">
        <span class="video-index" role="cell">${pad2(idx + 1)}</span>
        <div class="video-title-cell" role="cell"><span class="video-title" title="${esc(v.title)}${v.section_title ? ` · ${esc(v.section_title)}` : ''}">${esc(v.title)}</span></div>
        <span class="video-duration" role="cell">${fmtClock(v.duration)}</span>
        <span class="video-watched" role="cell">${fmtClock(watched)}</span>
        <div class="video-progress-cell" role="cell"><div class="video-mini-bar"><span style="width:${shownPct}%"></span></div><span class="video-progress-pct">${fmtPct(shownPct)}%</span></div>
        <span class="status-chip ${pres.chip}" role="cell"><i></i>${pres.label}</span>
      </div>`;
    });
    setHTML($('videoList'), rows);
    $('videoTableHead').hidden = filtered.length === 0;
    $('videoEmpty').hidden = filtered.length !== 0;
    if (!filtered.length) {
      $('videoEmptyTitle').textContent = '没有找到匹配的视频';
      $('videoEmptyText').textContent = '换个关键词试试，或清空当前搜索与筛选条件。';
      $('videoEmptyReset').hidden = !(query || S.videoFilter !== 'all');
    }
    $('videoFooterText').textContent = `共显示 ${filtered.length} 个视频${filtered.length !== videos.length ? ` · 全部 ${videos.length} 个` : ''}`;
  }

  // -------------------------------------------------------------------- logs
  const LEVEL_LABEL = { info: '信息', success: '成功', warn: '警告', error: '错误' };
  function renderLogs(s) {
    const logs = s.logs || [];
    const counts = { all: logs.length, info: 0, success: 0, warn: 0, error: 0 };
    for (const item of logs) counts[item.level] = (counts[item.level] || 0) + 1;
    document.querySelectorAll('#logFilters .log-filter').forEach((btn) => {
      const level = btn.dataset.logLevel;
      const active = level === S.logFilter;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
      const span = btn.querySelector('[data-log-count]');
      if (span) span.textContent = String(counts[level] || 0);
    });
    const filtered = S.logFilter === 'all' ? logs : logs.filter((x) => x.level === S.logFilter);
    $('logCountLabel').textContent = filtered.length === logs.length ? `共 ${logs.length} 条` : `显示 ${filtered.length} / ${logs.length} 条`;
    const sig = `${S.logFilter}|${logs.length}|${logs.length ? logs[logs.length - 1].time + logs[logs.length - 1].message : ''}`;
    const scroller = $('logScroller');
    if (sig !== S.logsSignature) {
      S.logsSignature = sig;
      let html = '';
      for (const item of filtered) {
        const lvl = ['info', 'success', 'warn', 'error'].includes(item.level) ? item.level : 'info';
        html += `<div class="log-row level-${lvl}" role="listitem"><span class="log-time">${esc(item.time)}</span><span class="log-level log-level-${lvl}">${LEVEL_LABEL[lvl]}</span><span class="log-message">${esc(item.message)}</span></div>`;
      }
      $('logLines').innerHTML = html;
      $('logLines').hidden = filtered.length === 0;
      $('logEmpty').hidden = filtered.length !== 0;
      if (!filtered.length) {
        $('logEmptyTitle').textContent = logs.length ? '该级别暂无日志' : '暂无运行日志';
        $('logEmptyText').textContent = logs.length ? '切换到「全部」查看其他运行记录。' : '开始后台学习或刷新课程后，这里会实时记录每一步动态。';
      }
      if (S.autoFollow && filtered.length) scroller.scrollTop = scroller.scrollHeight;
    }
    const right = document.querySelector('.log-status-right');
    if (right) {
      right.classList.toggle('is-paused', !S.autoFollow);
      $('logAutoLabel').textContent = S.autoFollow ? '实时跟随中' : '已暂停跟随';
    }
    $('logFollow').hidden = S.autoFollow;
  }

  // ------------------------------------------------------------------- login
  function renderLogin(s) {
    const auth = s.auth || {};
    const login = s.login || {};
    const splash = $('splash');
    const overlay = $('loginOverlay');
    if (auth.checking) {
      splash.hidden = false;
      overlay.hidden = true;
      return;
    }
    splash.hidden = true;
    const showLogin = !auth.authenticated;
    overlay.hidden = !showLogin;
    if (!showLogin) return;
    const state = login.state || 'idle';
    $('loginExpiredNotice').hidden = !(auth.expired || String(auth.message || '').includes('过期') || String(login.message || '').includes('过期'));
    if (auth.expired) $('loginTitle').innerHTML = '重新连接你的<br>砺儒云课堂';
    else $('loginTitle').innerHTML = '连接你的<br>砺儒云课堂';
    const steps = Array.from(document.querySelectorAll('#loginSteps .login-step'));
    let activeStep = 1, doneSteps = 0;
    if (state === 'opening') { activeStep = 1; doneSteps = 0; }
    else if (state === 'waiting') { activeStep = 2; doneSteps = 1; }
    else if (state === 'validating') { activeStep = 3; doneSteps = 2; }
    else { activeStep = 1; doneSteps = 0; }
    steps.forEach((li, idx) => {
      const n = idx + 1;
      li.classList.toggle('done', n <= doneSteps);
      li.classList.toggle('active', n === activeStep);
    });
    const busy = state === 'opening' || state === 'waiting' || state === 'validating';
    $('loginOpenBtn').disabled = busy;
    $('loginOpenSpinner').hidden = !busy;
    $('loginOpenLabel').textContent = state === 'opening' ? '正在打开 Chrome…' : state === 'waiting' ? '等待 Chrome 登录…' : state === 'validating' ? '正在验证会话…' : state === 'error' ? '重新打开 Chrome 登录' : '打开 Chrome 登录';
    const msgRow = $('loginMessageRow');
    const hasMessage = Boolean(login.message) && state !== 'idle' && state !== 'success' && !(state === 'opening' && !login.message);
    msgRow.hidden = !hasMessage;
    if (hasMessage) {
      const isError = state === 'error';
      msgRow.className = `login-message-row ${isError ? 'is-error' : ''}`;
      $('loginMessage').textContent = login.message;
      $('loginMessageSpinner').hidden = isError;
    }
    $('importCookieBtn').disabled = false;
  }

  function renderImportBanner(message, isError) {
    const banner = $('importBanner');
    if (!message) { banner.hidden = true; return; }
    banner.hidden = false;
    banner.className = `import-banner ${isError ? 'is-error' : ''}`;
    $('importMessage').textContent = message;
  }

  function openImportModal() {
    S.importOpen = true;
    $('importModal').hidden = false;
    renderImportBanner('', false);
    setTimeout(() => $('cookieInput').focus(), 40);
  }

  function closeImportModal() {
    if (S.importing) return;
    S.importOpen = false;
    $('importModal').hidden = true;
    $('cookieInput').value = '';
    renderImportBanner('', false);
  }

  function askConfirm({ title, message, okLabel = '确认', danger = false }) {
    return new Promise((resolve) => {
      S.confirm = { resolve };
      $('confirmTitle').textContent = title;
      $('confirmMessage').textContent = message;
      $('confirmOkLabel').textContent = okLabel;
      $('confirmOkBtn').className = `btn ${danger ? 'btn-danger' : 'btn-primary'}`;
      $('confirmIcon').className = `confirm-icon ${danger ? 'is-danger' : ''}`;
      $('confirmOkBtn').disabled = false;
      $('confirmSpinner').hidden = true;
      $('confirmModal').hidden = false;
      setTimeout(() => $('confirmCancelBtn').focus(), 40);
    });
  }

  function closeConfirm(result) {
    if (!S.confirm) return;
    const { resolve } = S.confirm;
    S.confirm = null;
    $('confirmModal').hidden = true;
    resolve(result);
  }

  // ----------------------------------------------------------------- actions
  async function fetchSnapshot() {
    if (S.fetching) return;
    S.fetching = true;
    try {
      const api = window.pywebview && window.pywebview.api;
      if (!api || typeof api.get_snapshot !== 'function') throw new Error('missing api');
      const s = await api.get_snapshot();
      if (s) handleSnapshot(s);
    } catch (err) {
      if (S.snapshot) toast(`无法连接应用后端：${String((err && err.message) || err)}`, 'error');
    } finally {
      S.fetching = false;
    }
  }

  function handleSnapshot(s) {
    const prev = S.snapshot;
    S.snapshot = s;
    if (s.app && s.app.repo_url) {
      S.repoUrl = s.app.repo_url;
    }
    initSelection(s);
    // Clear stale course id after refresh
    if (S.activeCourseId && !(s.catalog.courses || []).some((c) => Number(c.id) === Number(S.activeCourseId) && c.has_videos)) S.activeCourseId = null;
    const rt = s.runtime || {};
    const terminal = new Set(['completed', 'partial', 'cancelled', 'error', 'auth_required']);
    if (prev) {
      const prevStatus = prev.runtime && prev.runtime.status;
      if (rt.status !== prevStatus) {
        if (rt.status === 'completed') toast(rt.message || '全部视频已完成。', 'success', 5200);
        else if (rt.status === 'partial') toast(rt.message || '仍有视频未完成。', 'warn', 5200);
        else if (rt.status === 'error') toast(rt.message || '任务异常，请查看监控说明。', 'error', 6000);
        else if (rt.status === 'cancelled' && prevStatus !== 'idle') toast('任务已停止，已完成的服务端进度会保留。', 'info');
        else if (rt.status === 'auth_required') toast('登录会话已过期，请重新登录。', 'warn', 5200);
      }
    }
    if (terminal.has(rt.status)) S.starting = false;
    if (['running', 'paused'].includes(rt.status)) S.starting = false;
    renderAll(s);
  }

  function renderAll(s) {
    renderLogin(s);
    if (!s.auth.authenticated && s.auth.checking === false) {
      renderLogin(s);
      return;
    }
    renderChrome(s);
    renderHero(s);
    renderCourses(s);
    renderMonitor(s);
    renderDetail(s);
    renderLogs(s);
  }

  function switchView(view) {
    if (!['dashboard', 'detail', 'logs'].includes(view)) return;
    S.view = view;
    document.querySelectorAll('[data-view-panel]').forEach((panel) => {
      const active = panel.dataset.viewPanel === view;
      panel.hidden = !active;
      panel.classList.toggle('is-active', active);
      if (active) {
        panel.classList.remove('is-entering');
        void panel.offsetWidth;
        panel.classList.add('is-entering');
      }
    });
    $('mainScroll').scrollTop = 0;
    if (S.snapshot) {
      renderChrome(S.snapshot);
      renderDetail(S.snapshot);
      renderLogs(S.snapshot);
      if (view === 'logs' && S.autoFollow) {
        const sc = $('logScroller');
        requestAnimationFrame(() => { sc.scrollTop = sc.scrollHeight; });
      }
    }
  }

  async function doAction(name, payload) {
    if (name === 'refresh') {
      const res = await apiCall('refresh_courses');
      if (!res.ok) toast(res.message || '刷新失败', 'warn');
      await fetchSnapshot();
    } else if (name === 'start') {
      if (S.starting) return;
      const ids = Array.from(S.selected);
      if (!ids.length) { toast('请先选择至少一门含视频的课程。', 'warn'); return; }
      S.starting = true;
      if (S.snapshot) renderMonitor(S.snapshot);
      const res = await apiCall('start_task', ids);
      S.starting = false;
      if (!res.ok) toast(res.message || '无法开始任务', 'warn');
      else toast(res.message || '后台学习已开始。', 'success');
      await fetchSnapshot();
    } else if (name === 'pause') {
      const res = await apiCall('pause_task');
      if (!res.ok) toast(res.message || '暂停失败', 'warn');
      await fetchSnapshot();
    } else if (name === 'resume') {
      const res = await apiCall('resume_task');
      if (!res.ok) toast(res.message || '继续失败', 'warn');
      await fetchSnapshot();
    } else if (name === 'stop') {
      const st = S.snapshot && selectionStats(S.snapshot);
      const ok = await askConfirm({
        title: '停止当前学习任务？',
        message: '停止后不会清空已写入砺儒云的观看进度，可以稍后再次开始从当前进度续跑。',
        okLabel: '停止任务',
        danger: true,
      });
      if (!ok) return;
      const res = await apiCall('stop_task');
      if (!res.ok) toast(res.message || '停止失败', 'warn');
      else toast('正在安全停止并保存进度…', 'info');
      await fetchSnapshot();
    } else if (name === 'open-logs') {
      switchView('logs');
    } else if (name === 'open-course') {
      S.activeCourseId = Number(payload.courseId);
      S.videoFilter = 'all';
      S.search = '';
      $('videoSearch').value = '';
      switchView('detail');
      if (S.snapshot) renderDetail(S.snapshot);
    } else if (name === 'select-course-chip') {
      S.activeCourseId = Number(payload.courseId);
      S.videoFilter = 'all';
      S.search = '';
      $('videoSearch').value = '';
      if (S.snapshot) renderDetail(S.snapshot);
    }
  }

  // ------------------------------------------------------------------ events
  function bindEvents() {
    document.querySelectorAll('.nav-item[data-view]').forEach((btn) => {
      btn.addEventListener('click', () => switchView(btn.dataset.view));
    });

    $('refreshBtn').addEventListener('click', () => doAction('refresh'));
    $('detailRefreshBtn').addEventListener('click', () => doAction('refresh'));
    $('backToDashboard').addEventListener('click', () => switchView('dashboard'));
    $('clearSessionBtn').addEventListener('click', async () => {
      const rt = S.snapshot && S.snapshot.runtime;
      if (rt && ACTIVE_STATUSES.has(rt.status)) { toast('后台任务正在运行，请先停止任务再退出登录。', 'warn'); return; }
      const ok = await askConfirm({
        title: '清除本机登录会话？',
        message: '将删除本机加密保存的会话 Cookie，并退出当前账号连接。云端学习进度不会受到影响，下次使用需要重新登录。',
        okLabel: '清除会话',
        danger: true,
      });
      if (!ok) return;
      const res = await apiCall('clear_session');
      if (!res.ok) toast(res.message || '清除失败', 'warn');
      else toast(res.message || '已清除本机登录会话。', 'success');
      await fetchSnapshot();
      if (S.snapshot) renderAll(S.snapshot);
    });
    $('githubLink').addEventListener('click', async () => {
      const url = (S.snapshot && S.snapshot.app && S.snapshot.app.repo_url) || S.repoUrl || 'https://github.com/Yuhiko495/liru-watcher';
      const res = await apiCall('open_external', url);
      if (!res.ok) toast(res.message || '无法打开浏览器', 'warn');
    });
    $('courseFilters').addEventListener('click', (ev) => {
      const btn = ev.target.closest('[data-course-filter]');
      if (!btn) return;
      S.courseFilter = btn.dataset.courseFilter === 'videos' ? 'videos' : 'all';
      if (S.snapshot) renderCourses(S.snapshot);
    });
    $('courseList').addEventListener('click', (ev) => {
      const flt = ev.target.closest('[data-course-filter]');
      if (flt) {
        S.courseFilter = flt.dataset.courseFilter === 'videos' ? 'videos' : 'all';
        if (S.snapshot) renderCourses(S.snapshot);
        return;
      }
      const action = ev.target.closest('[data-action]');
      if (!action) return;
      if (action.dataset.action === 'open-course') doAction('open-course', { courseId: action.dataset.courseId });
      else doAction(action.dataset.action);
    });
    $('courseList').addEventListener('change', (ev) => {
      const input = ev.target.closest('input[data-course-select]');
      if (!input) return;
      const id = Number(input.dataset.courseSelect);
      if (input.checked) S.selected.add(id); else S.selected.delete(id);
      persistSelection();
      if (S.snapshot) {
        renderCourses(S.snapshot);
        renderHero(S.snapshot);
        renderMonitor(S.snapshot);
        renderChrome(S.snapshot);
      }
    });
    $('monitorBody').addEventListener('click', (ev) => {
      const action = ev.target.closest('[data-action]');
      if (!action) return;
      doAction(action.dataset.action);
    });
    $('detailChips').addEventListener('click', (ev) => {
      const btn = ev.target.closest('[data-action="select-course-chip"]');
      if (btn) doAction('select-course-chip', { courseId: btn.dataset.courseId });
    });
    $('videoTabs').addEventListener('click', (ev) => {
      const btn = ev.target.closest('[data-video-filter]');
      if (!btn) return;
      S.videoFilter = btn.dataset.videoFilter || 'all';
      if (S.snapshot) renderDetail(S.snapshot);
    });
    $('videoSearch').addEventListener('input', (ev) => {
      S.search = ev.target.value || '';
      if (S.snapshot) renderDetail(S.snapshot);
    });
    $('searchClear').addEventListener('click', () => {
      S.search = '';
      $('videoSearch').value = '';
      $('videoSearch').focus();
      if (S.snapshot) renderDetail(S.snapshot);
    });
    $('videoEmptyReset').addEventListener('click', () => {
      S.search = '';
      $('videoSearch').value = '';
      S.videoFilter = 'all';
      if (S.snapshot) renderDetail(S.snapshot);
    });
    $('logFilters').addEventListener('click', (ev) => {
      const btn = ev.target.closest('[data-log-level]');
      if (!btn) return;
      S.logFilter = btn.dataset.logLevel || 'all';
      S.logsSignature = '';
      if (S.snapshot) renderLogs(S.snapshot);
    });
    $('logScroller').addEventListener('scroll', () => {
      const sc = $('logScroller');
      const nearBottom = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 36;
      if (nearBottom !== S.autoFollow) {
        S.autoFollow = nearBottom;
        if (S.snapshot) renderLogs(S.snapshot);
      }
    });
    $('logFollow').addEventListener('click', () => {
      S.autoFollow = true;
      const sc = $('logScroller');
      sc.scrollTop = sc.scrollHeight;
      if (S.snapshot) renderLogs(S.snapshot);
    });

    // Login
    $('loginOpenBtn').addEventListener('click', async () => {
      if (!S.snapshot) return;
      const state = (S.snapshot.login && S.snapshot.login.state) || 'idle';
      if (['opening', 'waiting', 'validating'].includes(state)) return;
      const res = await apiCall('open_login');
      if (!res.ok) toast(res.message || '无法启动 Chrome 登录', 'error', 5200);
      await fetchSnapshot();
    });
    $('importCookieBtn').addEventListener('click', openImportModal);
    $('importCloseBtn').addEventListener('click', closeImportModal);
    $('importCancelBtn').addEventListener('click', closeImportModal);
    document.querySelectorAll('[data-modal-close="import"]').forEach((node) => node.addEventListener('click', closeImportModal));
    $('importModal').addEventListener('keydown', (ev) => { if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) $('importSubmitBtn').click(); });
    $('cookieInput').addEventListener('input', () => { if (!$('importBanner').hidden) renderImportBanner('', false); });
    $('copySnippetBtn').addEventListener('click', async () => {
      const text = 'copy(document.cookie)';
      let copied = false;
      try { await navigator.clipboard.writeText(text); copied = true; } catch (_) { copied = false; }
      if (!copied) {
        const ta = document.createElement('textarea');
        ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.appendChild(ta); ta.select();
        try { copied = document.execCommand('copy'); } catch (_) { copied = false; }
        ta.remove();
      }
      const btn = $('copySnippetBtn');
      btn.textContent = copied ? '已复制' : '请手动复制';
      setTimeout(() => { btn.textContent = '复制'; }, 1800);
    });
    $('importSubmitBtn').addEventListener('click', async () => {
      if (S.importing) return;
      const raw = $('cookieInput').value || '';
      if (!raw.trim()) { renderImportBanner('请先粘贴从浏览器复制的会话内容。', true); return; }
      S.importing = true;
      $('importSubmitBtn').disabled = true;
      $('importSpinner').hidden = false;
      $('importSubmitLabel').textContent = '正在验证…';
      renderImportBanner('', false);
      const res = await apiCall('import_cookie', raw);
      S.importing = false;
      $('importSubmitBtn').disabled = false;
      $('importSpinner').hidden = true;
      $('importSubmitLabel').textContent = '导入会话';
      if (res.ok) {
        $('cookieInput').value = '';
        renderImportBanner(res.message || '会话验证成功。', false);
        toast(res.message || '会话导入成功', 'success');
        setTimeout(() => { S.importing = false; S.importOpen = false; $('importModal').hidden = true; renderImportBanner('', false); }, 450);
        await fetchSnapshot();
        if (S.snapshot) renderAll(S.snapshot);
      } else {
        renderImportBanner(res.message || '会话无效，请重新复制。', true);
      }
    });
    $('confirmCancelBtn').addEventListener('click', () => closeConfirm(false));
    document.querySelectorAll('[data-modal-close="confirm"]').forEach((node) => node.addEventListener('click', () => closeConfirm(false)));
    $('confirmOkBtn').addEventListener('click', () => closeConfirm(true));
    document.addEventListener('keydown', (ev) => {
      if (ev.key !== 'Escape') return;
      if (!$('confirmModal').hidden) closeConfirm(false);
      else if (!$('importModal').hidden) closeImportModal();
    });
  }

  async function init() {
    if (location.search.includes('demo=1') && !(window.pywebview && window.pywebview.api)) {
      await new Promise((resolve) => {
        const sc = document.createElement('script');
        sc.src = 'demo.js';
        sc.onload = resolve;
        sc.onerror = resolve;
        document.head.appendChild(sc);
      });
    }
    let waited = 0;
    while (!(window.pywebview && window.pywebview.api)) {
      await sleep(50);
      waited += 50;
      if (waited > 12000) {
        $('splashText').textContent = '无法连接应用后端，请重新启动软件。';
        return;
      }
    }
    bindEvents();
    await fetchSnapshot();
    const loop = async () => {
      await fetchSnapshot();
      S.pollTimer = setTimeout(loop, 500);
    };
    S.pollTimer = setTimeout(loop, 500);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
