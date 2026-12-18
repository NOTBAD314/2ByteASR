// SPDX-License-Identifier: GPL-3.0-only
export const extension = globalThis.browser ?? globalThis.chrome;
export const tr = name => extension.i18n.getMessage(name);
export const MAX_BATCH = 20;
export const LEGACY_MODES = ["both", "subtitles", "recognize"];
export const MODES = [...LEGACY_MODES, "video", "audio"];
const nativeErrors = new Set(["desktop_busy", "invalid_message", "desktop_unavailable", "incompatible"]);

export function nativeError(code) {
    return nativeErrors.has(code) ? code : "unavailable";
}

export function videoCookies(records, target, names) {
    const {hostname, pathname} = new URL(target);
    return records.filter(record => {
        if (record.partitionKey?.topLevelSite || record.firstPartyDomain || !names.test(record.name)) return false;
        const domain = record.domain.replace(/^\./, "");
        const domainMatches = hostname === domain || (record.domain.startsWith(".") && hostname.endsWith("." + domain));
        const pathMatches = pathname === record.path || pathname.startsWith(
            record.path.endsWith("/") ? record.path : record.path + "/");
        return domainMatches && pathMatches;
    }).map(record => ({
        domain: record.domain, path: record.path, secure: record.secure,
        expires: Math.floor(record.expirationDate || 0), name: record.name,
        value: record.value, http_only: record.httpOnly
    }));
}
const youtube = new Set(["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"]);
const bilibili = new Set(["bilibili.com", "www.bilibili.com", "m.bilibili.com"]);

export function videoURL(raw) {
    if (typeof raw !== "string") return null;
    const value = raw.trim();
    if (!value || value.length > 4096 || /[\s\x00-\x20\x7f]/.test(value)) return null;
    try {
        const url = new URL(value);
        if (!["https:", "http:"].includes(url.protocol) || url.port || url.username || url.password) return null;
        if (Array.from(url.searchParams.keys()).some(key => /^(?:set-)?cookies?$/i.test(key))) return null;
        if (/(?:youtube\.com|youtu\.be|bilibili\.com|b23\.tv)\./.test(url.hostname)) return null;
        if (youtube.has(url.hostname)) {
            let id = null;
            if (url.hostname === "youtu.be") id = url.pathname.replace(/^\/|\/$/g, "");
            else if (url.pathname === "/watch") id = url.searchParams.get("v");
            else id = url.pathname.match(/^\/(?:shorts|live|embed)\/([A-Za-z0-9_-]{11})\/?$/)?.[1];
            return /^[A-Za-z0-9_-]{11}$/.test(id || "") ? "https://www.youtube.com/watch?v=" + id : null;
        }
        if (bilibili.has(url.hostname)) {
            const match = url.pathname.match(/^\/video\/(BV[A-Za-z0-9]{10}|av\d+)\/?$/);
            if (match) {
                const page = url.searchParams.getAll("p").at(-1) ?? "1";
                if (!/^\d+$/.test(page) || Number(page) < 1 || Number(page) > 10000) return null;
                return "https://www.bilibili.com/video/" + match[1] + "?p=" + Number(page);
            }
            if (!/^\/bangumi\/play\/ep\d+\/?$/.test(url.pathname)) return null;
        }
        return url.href.length <= 4096 ? url.href : null;
    } catch {
        return null;
    }
}

export function siteType(value) {
    if (!value) return "";
    const host = new URL(value).hostname;
    return youtube.has(host) ? "youtube" : bilibili.has(host) ? "bilibili" : "web";
}

export function batchRows(text) {
    const seen = new Set();
    return text.split(/\r?\n/).flatMap((line, index) => {
        if (!line.trim()) return [];
        const url = videoURL(line);
        const status = url === null ? "invalid" : seen.has(url) ? "duplicate" : "valid";
        if (status === "valid") seen.add(url);
        return [{index, text: line.trim(), url, status}];
    });
}

export function native(message) {
    const payload = {version: 1, ...message};
    if (payload.version === 2 && payload.action === "download") {
        payload.request_id = crypto.randomUUID().replaceAll("-", "");
        payload.issued_at = Math.floor(Date.now() / 1000);
    }
    return extension.runtime.sendNativeMessage("org.twobyteasr.helper", payload);
}
