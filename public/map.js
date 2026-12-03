(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  var svg, tip, feedCache;

  function el(tag, attrs, parent) {
    var e = document.createElementNS(NS, tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (parent) parent.appendChild(e);
    return e;
  }

  function nodeSize(bot) {
    var n = bot.events_24h || 0;
    return Math.max(8, Math.min(18, 8 + Math.sqrt(n) * 2.2));
  }

  function draw(feed) {
    feedCache = feed;
    svg = document.getElementById("map");
    tip = document.getElementById("tip");
    if (!svg) return;
    while (svg.firstChild) svg.removeChild(svg.firstChild);

    var clusters = BotMap.clusterMap(feed);
    var gLinks = el("g", { class: "links" }, svg);
    var gHubs = el("g", { class: "hubs" }, svg);
    var gBots = el("g", { class: "bots" }, svg);

    feed.clusters.forEach(function (c) {
      var hub = c.hub || { x: 640, y: 400 };
      el("circle", { cx: hub.x, cy: hub.y, r: 36, fill: c.color, "fill-opacity": "0.08", stroke: c.color, "stroke-opacity": "0.35" }, gHubs);
      var label = el("text", {
        x: hub.x, y: hub.y - 44, "text-anchor": "middle",
        fill: c.color, "font-size": "13", "font-weight": "600"
      }, gHubs);
      label.textContent = c.name;
    });

    feed.bots.forEach(function (bot) {
      var c = clusters[bot.cluster] || { color: "#8b93a7", hub: { x: 640, y: 720 }, name: bot.cluster };
      var hub = c.hub || { x: 640, y: 720 };
      el("line", {
        x1: hub.x, y1: hub.y, x2: bot.x, y2: bot.y,
        stroke: c.color, "stroke-opacity": "0.28", "stroke-width": "1.2"
      }, gLinks);

      var g = el("g", { class: "bot-node", "data-id": bot.id, transform: "translate(" + bot.x + " " + bot.y + ")", style: "cursor:pointer" }, gBots);
      var size = nodeSize(bot);
      if (bot.status === "active") {
        el("circle", { r: size, class: "pulse-ring", stroke: c.color, "stroke-width": "2" }, g);
      }
      var opacity = bot.status === "idle" ? "0.45" : "1";
      el("circle", {
        r: size, fill: c.color, stroke: "#fff", "stroke-width": "1.2",
        "fill-opacity": opacity, filter: bot.status === "recent" || bot.status === "active" ? "url(#glow)" : ""
      }, g);
      var t = el("text", { y: size + 14, "text-anchor": "middle", fill: "#eef2ff", "font-size": "11" }, g);
      t.textContent = bot.name;
      g.addEventListener("pointerenter", function (ev) { showTip(ev, bot, c); });
      g.addEventListener("pointermove", function (ev) { moveTip(ev); });
      g.addEventListener("pointerleave", hideTip);
      g.addEventListener("click", function (ev) { showTip(ev, bot, c); });
    });

    var defs = el("defs", {}, null);
    svg.insertBefore(defs, svg.firstChild);
    var filter = el("filter", { id: "glow", x: "-50%", y: "-50%", width: "200%", height: "200%" }, defs);
    el("feGaussianBlur", { stdDeviation: "2.4", result: "b" }, filter);
    var merge = el("feMerge", {}, filter);
    el("feMergeNode", { in: "b" }, merge);
    el("feMergeNode", { in: "SourceGraphic" }, merge);

    applyFilter();
  }

  function showTip(ev, bot, cluster) {
    if (!tip) return;
    tip.textContent = "";
    var b = document.createElement("b"); b.textContent = bot.name; tip.appendChild(b);
    var role = document.createElement("div"); role.className = "role"; role.textContent = bot.role; tip.appendChild(role);
    var meta = document.createElement("div"); meta.className = "meta";
    meta.appendChild(document.createTextNode(cluster.name + " · " + (BotMap.STATUS_LABEL[bot.status] || bot.status)));
    meta.appendChild(document.createElement("br"));
    meta.appendChild(document.createTextNode(bot.doing_now + " · 24小时 " + bot.events_24h + " 次"));
    meta.appendChild(document.createElement("br"));
    meta.appendChild(document.createTextNode(bot.last_active ? (BotMap.fmtTime(bot.last_active) + " · " + BotMap.ago(bot.last_active)) : "尚无活动"));
    tip.appendChild(meta);
    tip.style.display = "block";
    moveTip(ev);
  }

  function moveTip(ev) {
    if (!tip) return;
    var stage = tip.parentElement.getBoundingClientRect();
    var x = ev.clientX - stage.left + 14;
    var y = ev.clientY - stage.top + 14;
    if (x + tip.offsetWidth > stage.width - 8) x = ev.clientX - stage.left - tip.offsetWidth - 8;
    if (y + tip.offsetHeight > stage.height - 8) y = ev.clientY - stage.top - tip.offsetHeight - 8;
    tip.style.left = Math.max(8, x) + "px";
    tip.style.top = Math.max(8, y) + "px";
  }

  function hideTip() { if (tip) tip.style.display = "none"; }

  function applyFilter() {
    if (!feedCache || !svg) return;
    var q = BotMap.getQuery();
    var cluster = BotMap.getCluster();
    var shown = 0;
    Array.prototype.forEach.call(svg.querySelectorAll(".bot-node"), function (node) {
      var bot = feedCache.bots.filter(function (b) { return b.id === node.getAttribute("data-id"); })[0];
      if (!bot) return;
      var hit = BotMap.matches(bot, q, cluster);
      node.classList.toggle("is-dimmed", !hit);
      node.classList.toggle("is-hit", hit && (!!q || cluster !== "all"));
      if (hit) shown += 1;
    });
    BotMap.showEmpty(shown === 0);
  }

  BotMap.onFilter(applyFilter);
  BotMap.start(draw);
})();
