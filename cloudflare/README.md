# Cloudflare Workers 每分钟自动 Fork

本目录提供 Cloudflare Worker 版本：每分钟检查一次 `moxuan1121` 新建的公开、非 Fork 仓库，并自动 Fork 到 `xiaofeifei996`。

## 监控规则

- 首次运行只建立基线，不会 Fork 已经存在的仓库。
- 后续只处理基线之后新建的公开、非 Fork 仓库。
- Fork 失败会保留待重试 ID。
- GitHub Token 只保存在 Cloudflare Worker Secret，不写入代码。
- 状态保存在 Cloudflare KV。

## 部署（iPhone 浏览器也可操作）

1. 打开 Cloudflare Dashboard：https://dash.cloudflare.com/
2. 进入 **Workers & Pages**，创建一个 Worker，名称例如 `github-auto-fork`。
3. 将本目录的 `worker.js` 全部内容粘贴到 Worker 编辑器并部署。
4. 在 Worker 的 **Settings → Bindings** 中添加 KV Namespace：
   - Variable name：`STATE`
   - 先创建一个新的 KV namespace，例如 `github-auto-fork-state`，再绑定它。
5. 在 **Settings → Variables and Secrets** 添加 Secret：
   - Name：`GITHUB_TOKEN`
   - Value：你的 GitHub Fine-grained PAT（不要发送给任何人）。
6. 在 **Settings → Triggers → Cron Triggers** 添加：`* * * * *`。
7. 保存后到 **Logs / Observability** 查看执行日志。

## GitHub Token 权限

Token 所属账号必须是 `xiaofeifei996`。建议使用 Fine-grained PAT，并仅授予 Fork 所需的公开仓库访问与创建 Fork 权限。若 API 返回 403/404，请按 GitHub 对 Fork API 的当前权限要求调整 Token；不要把 Token 放进源码或聊天。

## 首次运行

第一次 Cron 触发只写入基线，输出 `initialized: true`。之后每分钟运行并处理新仓库。可以在 Worker Logs 查看结果。

## 现有 GitHub Actions

原有 GitHub Actions 每 5 分钟计划任务目前保留作备用。Cloudflare Worker 部署并确认正常后，可在 GitHub Actions 中停用旧的 schedule，避免两套任务同时操作。
