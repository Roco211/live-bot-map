(function () {
  "use strict";

  var CONFIG = window.BOT_MAP_CONFIG || {};
  var FEED_URL = window.FEED_URL || CONFIG.FEED_URL || "status.json";
  var DISPLAY_TZ = window.DISPLAY_TZ || CONFIG.DISPLAY_TZ || "Asia/Shanghai";
  var TZ_ABBR = window.BOT_MAP_TZ_ABBR || CONFIG.DISPLAY_TZ_ABBR || "CST";
  var POLL = (CONFIG.POLL_SECONDS || 60) * 1000;
  var STALE_MIN = CONFIG.STALE_AFTER_MINUTES || 90;

  var STATUS_LABEL = { active: "活跃", recent: "最近活跃", idle: "空闲" };
  var EMAIL_RE = /[\w.+-]+@[\w.-]+\.\w+/;
  var URL_RE = /https?:\/\/|www\./i;
  var UUID_RE = /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/i;
  var COLOR_RE = /^#[0-9A-Fa-f]{6}$/;
  var ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;
  var DOING = { "空闲": 1, "正在回复": 1, "工作中": 1, "运行例程": 1 };
  var TICKER = { "收到消息": 1, "作出回复": 1, "例程开始": 1, "运行了例程": 1 };
  var STATUS = { active: 1, recent: 1, idle: 1 };

  function looksSafe(s, max) {
    return typeof s === "string" && s.length > 0 && s.length <= (max || 240) && !EMAIL_RE.test(s) && !URL_RE.test(s) && !UUID_RE.test(s);
  }

  function isIso(s) {
    if (s == null) return true;
    if (typeof s !== "string") return false;
    var t = Date.parse(s);
    return !isNaN(t);
  }

  function validate(feed) {
    if (!feed || feed.schema !== 1 || !Array.isArray(feed.bots) || !Array.isArray(feed.clusters) || !Array.isArray(feed.ticker)) return false;
    var ids = {};
    for (var i = 0; i < feed.clusters.length; i++) {
      var c = feed.clusters[i];
      if (!ID_RE.test(c.id) || !looksSafe(c.name, 80) || !COLOR_RE.test(c.color)) return false;
      ids[c.id] = c;
    }
    for (var j = 0; j < feed.bots.length; j++) {
      var b = feed.bots[j];
      if (!ID_RE.test(b.id) || !looksSafe(b.name, 80) || !looksSafe(b.role, 240)) return false;
      if (!ids[b.cluster] || !STATUS[b.status] || !DOING[b.doing_now] || !isIso(b.last_active)) return false;
      if (typeof b.events_24h !== "number" || b.events_24h < 0) return false;
    }
    for (var k = 0; k < feed.ticker.length; k++) {
      var t = feed.ticker[k];
      if (!isIso(t.at) || !looksSafe(t.bot, 80) || !ids[t.cluster] || !TICKER[t.label]) return false;
    }
    return true;
  }

  function fmtTime(iso) {
    if (!iso) return "尚无活动";
    try {
      var d = new Date(iso);
      return new Intl.DateTimeFormat("zh-CN", {
        timeZone: DISPLAY_TZ,
        month: "numeric",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false
      }).format(d) + " " + TZ_ABBR;
    } catch (e) {
      return "";
    }
  }

  function ago(iso) {
    if (!iso) return "";
    var ms = Date.now() - Date.parse(iso);
    if (isNaN(ms) || ms < 0) ms = 0;
    var m = Math.floor(ms / 60000);
    if (m < 1) return "刚刚";
    if (m < 60) return m + " 分钟前";
    var h = Math.floor(m / 60);
    if (h < 24) return h + " 小时前";
    return Math.floor(h / 24) + " 天前";
  }

  function feedAge(iso) {
    if (!iso) return "";
    var ms = Date.now() - Date.parse(iso);
    if (isNaN(ms) || ms < 0) ms = 0;
    var m = Math.floor(ms / 60000);
    if (m < 1) return "刚刚更新";
    return "更新于 " + m + " 分钟前";
  }

  function setText(id, text) {
    var el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  function showBanner(msg) {
    var el = document.getElementById("banner");
    if (!el) return;
    el.style.display = msg ? "block" : "none";
    el.textContent = msg || "";
  }

  function renderChrome(feed) {
    var counts = feed.counts || {};
    setText("c-bots", String(counts.bots != null ? counts.bots : feed.bots.length));
    setText("c-active", String(counts.active != null ? counts.active : feed.bots.filter(function (b) { return b.status === "active"; }).length));
    setText("c-today", String(counts.today != null ? counts.today : 0));
    var live = document.getElementById("live");
    var ageMin = (Date.now() - Date.parse(feed.generated_at)) / 60000;
    if (live) live.classList.toggle("stale", isNaN(ageMin) || ageMin > STALE_MIN);
    setText("live-text", isNaN(ageMin) || ageMin > STALE_MIN ? "STALE" : "LIVE");
    setText("updated", feedAge(feed.generated_at));
    renderTicker(feed);
    renderFilters(feed);
  }

  function renderTicker(feed) {
    var root = document.getElementById("ticker");
    if (!root) return;
    root.textContent = "";
    if (!feed.ticker.length) {
      var empty = document.createElement("span");
      empty.textContent = "暂无最近活动。";
      root.appendChild(empty);
      return;
    }
    feed.ticker.forEach(function (item) {
      var span = document.createElement("span");
      var b = document.createElement("b");
      b.textContent = item.bot;
      span.appendChild(b);
      span.appendChild(document.createTextNode(" " + item.label + " · " + ago(item.at)));
      root.appendChild(span);
    });
  }

  var currentCluster = "all";
  var filterCbs = [];

  function renderFilters(feed) {
    var root = document.getElementById("filters");
    if (!root || root.dataset.ready === "1") return;
    root.textContent = "";
    function addChip(id, name, color) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.dataset.cluster = id;
      btn.textContent = name;
      if (color) btn.style.color = color;
      btn.setAttribute("aria-pressed", id === currentCluster ? "true" : "false");
      btn.addEventListener("click", function () {
        currentCluster = id;
        Array.prototype.forEach.call(root.querySelectorAll(".chip"), function (c) {
          c.setAttribute("aria-pressed", c.dataset.cluster === currentCluster ? "true" : "false");
        });
        filterCbs.forEach(function (fn) { fn(); });
      });
      root.appendChild(btn);
    }
    addChip("all", "全部");
    feed.clusters.forEach(function (c) { addChip(c.id, c.name, c.color); });
    root.dataset.ready = "1";
  }

  function matches(bot, query, cluster) {
    if (cluster && cluster !== "all" && bot.cluster !== cluster) return false;
    if (!query) return true;
    var q = query.trim().toLowerCase();
    return bot.name.toLowerCase().indexOf(q) !== -1 || bot.role.toLowerCase().indexOf(q) !== -1;
  }

  function onFilter(fn) { filterCbs.push(fn); }

  function getQuery() {
    var el = document.getElementById("search");
    return el ? el.value : "";
  }

  function getCluster() { return currentCluster; }

  function clusterMap(feed) {
    var m = {};
    feed.clusters.forEach(function (c) { m[c.id] = c; });
    return m;
  }

  async function load(onData) {
    try {
      var res = await fetch(FEED_URL + "?t=" + Date.now(), { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      var feed = await res.json();
      if (!validate(feed)) {
        showBanner("数据源未通过安全校验，已停止展示。");
        return;
      }
      showBanner("");
      renderChrome(feed);
      onData(feed);
    } catch (err) {
      showBanner("暂时无法加载活动数据。请稍后重试。");
    }
  }

  function start(onData) {
    var search = document.getElementById("search");
    if (search) search.addEventListener("input", function () { filterCbs.forEach(function (fn) { fn(); }); });
    load(onData);
    setInterval(function () { load(onData); }, POLL);
  }

  window.BotMap = {
    STATUS_LABEL: STATUS_LABEL,
    validate: validate,
    fmtTime: fmtTime,
    ago: ago,
    matches: matches,
    onFilter: onFilter,
    getQuery: getQuery,
    getCluster: getCluster,
    clusterMap: clusterMap,
    showEmpty: function (show) {
      var el = document.getElementById("empty");
      if (el) el.style.display = show ? "block" : "none";
    },
    start: start
  };
})();
