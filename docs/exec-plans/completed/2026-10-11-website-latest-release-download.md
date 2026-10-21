# 2026-10-11：官网直接下载最新 Setup

## Goal
官网（Cloudflare Pages，`2byteasr.pages.dev`）的下载按钮直接下载 Windows 安装包，版本永远取 GitHub 上最新一次正式发布（`releases/latest`），发新版不用改网站。

## Non-goals
- 不发布 Release、不改仓库可见性、不动 v0.6.5 草稿（这些归 [0.6.5 发布计划](2026-10-11-release-0.6.5-component-updates.md)）。
- 不改桌面程序和它的更新检查。
- 不在网站上托管安装包本身（文件仍由 GitHub 提供）。

## Acceptance criteria
1. `/download/windows` 在有正式发布时 302 到该发布的 `2ByteASR-Setup-<版本>.exe`；没有正式发布时给出说明页，不跳到 404。
2. 只认已发布、非预发布的版本；草稿永不出现。
3. GitHub API 限流时仍能找到最新版本（退回网页的 `releases/latest` 跳转）；可选 `GITHUB_TOKEN`，私有仓库发布后也能下载。
4. 页面按钮显示实际最新版本与大小；取不到时退回构建时版本，离线单文件页指向线上地址。
5. `npm test` 通过（含新增的下载函数测试）；线上部署后实测说明页与 `/api/release`。

## Current state
- 2026-10-11：GitHub 上三个 Release 都是草稿（v0.6.5、0.5.0、0.2.6-test.2），仓库私有；`releases/latest` 返回 404。
- 页面“下载与版本说明”只链到 `github.com/NOTBAD314/2ByteASR/releases`，访客 404。

## Tasks
- [x] `website/server/latest-release.js`：查最新发布、挑附件、限流退回、私有仓库签名链接
- [x] Pages Functions：`functions/download/[name].js`（GET 与 HEAD）、`functions/api/release.js`
- [x] 页面：首屏与下载区按钮直连安装包，显示版本/大小，未发布时提示；CSP 允许同源请求
- [x] 三语文案、字体子集（只多“钮”）、测试
- [x] 推送 `main`，线上验证；更新 README、现状文档

## Findings
- 开工时三个 Release 都是草稿；做到一半用户公开了仓库并 Publish v0.6.5（10:53Z），`releases/latest` 随即可匿名取到。
- 第一次上线后 HEAD 请求没有函数接，落到静态站点拿到首页 HTML；下载管理器常先发 HEAD，已补 `onRequestHead`。
- Cloudflare 的 watch path `website/*` 生效：同时段 `main` 上的许可/发布提交都没有触发构建。

## Decisions
- 用 Pages Functions 在服务端解析最新发布，不在浏览器里直连 GitHub API：访客不受 GitHub 每 IP 60 次/小时限制，CSP 只需放开同源。
- 不设 `GITHUB_TOKEN`：仓库已公开，限流时有网页跳转兜底。仓库若改回私有再加。

## Blockers
无。

## Progress
- 2026-10-11 晚：`main` `8e3139a8`（功能）、`c0c313d0`（HEAD）。部署 `a33d7b53` 起生效。线上 `/api/release` = 0.6.5 / 1,009,166,375 字节；`/download/windows` GET、HEAD 都 302 到 v0.6.5 Setup，跟随后 206 `attachment; filename=2ByteASR-Setup-0.6.5.exe`；Edge 中/英/日三页按钮 href `/download/windows`，下载区显示“0.6.5 · 962 MB”，`/api/release` 200，控制台无错误。`npm test` 28/28。验收 1–5 全部满足；未发布状态的说明页只在单元测试里验证（线上已有正式发布，无法再现）。
