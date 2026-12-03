(function () {
  "use strict";
  var feedCache;

  function render(feed) {
    feedCache = feed;
    applyFilter();
  }

  function applyFilter() {
    var root = document.getElementById("cards");
    if (!root || !feedCache) return;
    root.textContent = "";
    var q = BotMap.getQuery();
    var cluster = BotMap.getCluster();
    var cmap = BotMap.clusterMap(feedCache);
    var shown = 0;
    feedCache.clusters.forEach(function (c) {
      var bots = feedCache.bots.filter(function (b) { return b.cluster === c.id && BotMap.matches(b, q, cluster); });
      if (!bots.length) return;
      var group = document.createElement("section");
      group.className = "group";
      var h = document.createElement("h2");
      h.textContent = c.name;
      h.style.color = c.color;
      group.appendChild(h);
      var grid = document.createElement("div");
      grid.className = "grid";
      bots.forEach(function (bot) {
        shown += 1;
        var card = document.createElement("article");
        card.className = "card";
        var header = document.createElement("header");
        var name = document.createElement("b");
        name.textContent = bot.name;
        var badge = document.createElement("span");
        badge.className = "badge " + bot.status;
        badge.textContent = BotMap.STATUS_LABEL[bot.status] || bot.status;
        header.appendChild(name);
        header.appendChild(badge);
        card.appendChild(header);
        var role = document.createElement("div");
        role.className = "role";
        role.textContent = bot.role;
        card.appendChild(role);
        var meta = document.createElement("div");
        meta.className = "meta";
        meta.textContent = bot.doing_now + " · 今日 " + bot.activity_today + " · 24小时 " + bot.events_24h + " · " + (bot.last_active ? BotMap.fmtTime(bot.last_active) : "尚无活动");
        card.appendChild(meta);
        grid.appendChild(card);
      });
      group.appendChild(grid);
      root.appendChild(group);
    });
    BotMap.showEmpty(shown === 0);
    cmap = cmap;
  }

  BotMap.onFilter(applyFilter);
  BotMap.start(render);
})();
