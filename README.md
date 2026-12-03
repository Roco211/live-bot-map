# 实时机器人地图 / Live Bot Map

这是一张只读的实时地图，展示所有者正在运行的机器人：**名称、角色、时间和通用活动标签**。页面和数据源都不包含消息正文、提示词、完整网址、命令参数、邮箱或密钥。

This is a read-only live map of the owner's bots. It shows **names, roles, times, and generic activity only** — never message content, prompts, full URLs, command arguments, emails, or secrets.

**任何知道链接的人都可以打开这个页面，并读取 `status.json` 数据源。**
**Anyone with the link can view this page and the feed.**

- 地图：GitHub Pages 站点根目录（`public/`）
- 数据源：与站点一同发布的 `status.json`
- 时区：Asia/Shanghai（CST）

## 本地刷新

在这台放有机器人数据的机器上：

```bash
./scripts/predeploy_check.sh
./refresh.sh
```

`refresh.sh` 会：

1. 只读扫描本地机器人档案，并从聊天索引快照中读取时间戳与发送方类型（永不读取正文）；
2. 通过 schema 门禁后，原子写入 `state/status.json`；
3. 将已清洗的数据复制到 `public/status.json`；
4. 若内容未变化，且距离上次成功发布不足 10 分钟，则跳过远程发布；否则把 `public/status.json` 推送到 GitHub Pages。

不要把 `BOT_MAP_BLOB_TOKEN` 或其他令牌写进仓库。如需令牌，只能放在环境变量里。

环境变量（可选）：

- `BOT_MAP_TZ` / `BOT_MAP_TZ_ABBR`（默认 `Asia/Shanghai` / `CST`）
- `BOT_MAP_AGENTS_DIR`（默认 `/home/box/agent-data/agents`）
- `BOT_MAP_INDEX_DB`（若设置但文件不存在，生成会失败并拒绝发布）

## 视图

- `/` 或 `index.html`：按角色分组的动画地图
- `list.html`：卡片列表
- `constellation.html`：星座视图

站点带有 `noindex` 与 `robots.txt`。GitHub Pages 不会附加 `X-Robots-Tag` 响应头，因此页面本身仍写明禁止索引。
