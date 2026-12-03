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
    return Math.max(3.5, Math.min(9, 3.5 + Math.sqrt(n) * 1.4));
  }

  function draw(feed) {
    feedCache = feed;
    svg = document.getElementById("constellation");
    tip = document.getElementById("tip");
    if (!svg) return;
    while (svg.firstChild) svg.removeChild(svg.firstChild);

    var defs = el("defs", {}, svg);
    var star = el("radialGradient", { id: "star" }, defs);
    el("stop", { offset: "0%", "stop-color": "#fff", "stop-opacity": "1" }, star);
    el("stop", { offset: "100%", "stop-color": "#fff", "stop-opacity": "0" }, star);

    var clusters = BotMap.clusterMap(feed);
    var byCluster = {};
    feed.bots.forEach(function (b) {
      (byCluster[b.cluster] || (byCluster[b.cluster] = [])).push(b);
    });

    var gLines = el("g", { class: "lines" }, svg);
    var gStars = el("g", { class: "stars" }, svg);

    Object.keys(byCluster).forEach(function (cid) {
      var members = byCluster[cid];
      var c = clusters[cid] || { color: "#8b93a7", name: cid, hub: { x: 640, y: 400 } };
      var hub = c.hub || { x: 640, y: 400 };
      members.forEach(function (bot) {
        el("line", {
          x1: hub.x, y1: hub.y, x2: bot.x, y2: bot.y,
          stroke: c.color, "stroke-opacity": "0.22", "stroke-width": "0.8"
        }, gLines);
      });
      for (var i = 0; i < members.length - 1; i++) {
        el("line", {
          x1: members[i].x, y1: members[i].y,
          x2: members[i + 1].x, y2: members[i + 1].y,
          stroke: c.color, "stroke-opacity": "0.45", "stroke-width": "1"
        }, gLines);
      }
      var label = el("text", {
        x: hub.x, y: hub.y, "text-anchor": "middle",
        fill: c.color, "font-size": "12", "fill-opacity": "0.85"
      }, gStars);
      label.textContent = c.name;
    });

    feed.bots.forEach(function (bot) {
      var c = clusters[bot.cluster] || { color: "#8b93a7", name: bot.cluster };
      var g = el("g", { class: "bot-node", "data-id": bot.id, transform: "translate(" + bot.x + " " + bot.y + ")", style: "cursor:pointer" }, gStars);
      var size = nodeSize(bot);
      if (bot.status === "active") {
        el("circle", { r: size * 2.2, fill: c.color, "fill-opacity": "0.18", class: "pulse-ring" }, g);
      }
      el("circle", { r: size * 2.6, fill: c.color, "fill-opacity": bot.status === "idle" ? "0.12" : "0.28" }, g);
      el("circle", { r: size, fill: bot.status === "idle" ? c.color : "#fff", "fill-opacity": bot.status === "idle" ? "0.55" : "0.95" }, g);
      g.addEventListener("pointerenter", function (ev) { showTip(ev, bot, c); });
      g.addEventListener("pointermove", moveTip);
      g.addEventListener("pointerleave", hideTip);
      g.addEventListener("click", function (ev) { showTip(ev, bot, c); });
    });

    applyFilter();
  }

  function showTip(ev, bot, cluster) {
    if (!tip) return;
    tip.textContent = "";
    var b = document.createElement("b"); b.textContent = bot.name; tip.appendChild(b);
    var role = document.createElement("div"); role.className = "role"; role.textContent = bot.role; tip.appendChild(role);
    var meta = document.createElement("div"); meta.className = "meta";
    meta.textContent = cluster.name + " · " + bot.doing_now + " · " + (bot.last_active ? BotMap.ago(bot.last_active) : "尚无活动");
    tip.appendChild(meta);
    tip.style.display = "block";
    moveTip(ev);
  }
  function moveTip(ev) {
    if (!tip) return;
    var stage = tip.parentElement.getBoundingClientRect();
    var x = ev.clientX - stage.left + 14;
    var y = ev.clientY - stage.top + 14;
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
      if (hit) shown += 1;
    });
    BotMap.showEmpty(shown === 0);
  }

  BotMap.onFilter(applyFilter);
  BotMap.start(draw);
})();
