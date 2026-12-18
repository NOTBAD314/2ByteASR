// SPDX-License-Identifier: GPL-3.0-only
import {batchRows, extension, LEGACY_MODES, MAX_BATCH, MODES, native, nativeError, siteType, tr, videoCookies, videoURL} from "./common.js";

const byId = id => document.getElementById(id);
const locale = byId("locale");
const theme = byId("theme");
const url = byId("url");
const input = byId("batch-links");
const authorize = byId("authorize");
const send = byId("send");
const tiles = Array.from(byId("operation").querySelectorAll("[role=radio]"));
const operation = {value: "both"};
const stack = byId("stack");
const swap = byId("swap");
const more = byId("more");
const menu = byId("more-menu");
const panels = [byId("standard-panel"), byId("batch-panel")];
const supportedAuth = {
    youtube: {
        domain: "youtube.com",
        origin: "*://*.youtube.com/*",
        names: /^(?:SID|HSID|SSID|APISID|SAPISID|LOGIN_INFO|SIDCC|YSC|PREF|SOCS|CONSENT|VISITOR_(?:INFO1_LIVE|PRIVACY_METADATA)|__Secure-[13]P(?:SID(?:CC|TS)?|APISID))$/
    },
    bilibili: {
        domain: "bilibili.com",
        origin: "*://*.bilibili.com/*",
        names: /^(?:SESSDATA|bili_jct|DedeUserID|DedeUserID__ckMd5|buvid3|buvid4|bili_ticket|bili_ticket_expires)$/
    }
};

let messages = {};
let selectedMode = 0;
let page = {};
let pageURL = null;
let authorizationPermissions = {};
let permissionCheck = 0;
let duration = null;
let edited = false;
let reading = 0;
let busy = false;
let connection = "checking";
let protocol = 1;
let supportedModes = LEGACY_MODES;
let feedback = {key: "", args: {}};

function translate(key, values = {}) {
    let value = messages[key]?.message ?? tr(key);
    for (const [field, replacement] of Object.entries(values)) {
        value = value.replaceAll("{" + field + "}", String(replacement));
    }
    return value;
}

async function loadLanguage() {
    const selection = locale.value;
    const language = /^zh[_-](?:TW|HK|MO|Hant)/i.test(extension.i18n.getUILanguage()) ? "zh_TW"
        : /^zh/i.test(extension.i18n.getUILanguage()) ? "zh_CN" : "en";
    const active = selection === "auto" ? language : selection;
    const response = await fetch(extension.runtime.getURL("_locales/" + active + "/messages.json"));
    if (selection !== locale.value) return;
    messages = await response.json();
    document.documentElement.lang = {zh_TW: "zh-Hant", zh_CN: "zh-Hans", en: "en"}[active];
    document.title = translate("title");
    for (const node of document.querySelectorAll("[data-text]")) node.textContent = translate(node.dataset.text);
    for (const node of document.querySelectorAll("[data-label]")) node.setAttribute("aria-label", translate(node.dataset.label));
    for (const node of document.querySelectorAll("[data-placeholder]")) node.placeholder = translate(node.dataset.placeholder);
    renderSwap();
    refreshPage();
    renderBatch();
    renderConnection();
    updateForm();
    showFeedback(feedback.key, feedback.args, feedback.error);
}

function savePreferences() {
    void extension.storage.local.set({helperLocale: locale.value, helperTheme: theme.value, helperOperation: operation.value});
}

function applyTheme() {
    document.documentElement.dataset.theme = theme.value;
}

function chooseOperation(value) {
    operation.value = value;
    for (const tile of tiles) {
        const selected = tile.dataset.value === value;
        tile.setAttribute("aria-checked", String(selected));
        tile.tabIndex = selected ? 0 : -1;
    }
}

function renderSwap() {
    // The other mode is the ticket peeking out under the front one.
    byId("swap-text").textContent = translate(selectedMode === 0 ? "swapToBatch" : "swapToPage");
    byId("swap-glyph").setAttribute("href", selectedMode === 0 ? "#i-stack" : "#i-one");
}

function chooseMode(index, dealt = false) {
    selectedMode = index;
    stack.dataset.front = index === 0 ? "standard" : "batch";
    for (const [position, panel] of panels.entries()) {
        panel.hidden = position !== index;
        if (dealt && position === index) {
            panel.classList.remove("dealt");
            void panel.offsetWidth;
            panel.classList.add("dealt");
        }
    }
    renderSwap();
    authorize.checked = false;
    renderBatch();
    updateForm();
}

function toggleMenu(open = menu.hidden) {
    menu.hidden = !open;
    more.setAttribute("aria-expanded", String(open));
}

function timeLabel(seconds) {
    const whole = Math.floor(seconds);
    const parts = whole >= 3600 ? [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60]
        : [Math.floor(whole / 60), whole % 60];
    return parts.map((part, index) => index ? String(part).padStart(2, "0") : part).join(":");
}

function refreshPage() {
    const site = siteType(pageURL);
    const title = byId("page-title");
    title.textContent = page.title || translate("pageUnavailable");
    title.title = page.title || "";
    byId("site-icon").dataset.site = site;
    const details = [pageURL ? new URL(pageURL).hostname : "", duration === null ? "" : timeLabel(duration)];
    byId("site-meta").textContent = details.filter(Boolean).join(" · ") || translate("editLink");
    byId("site-glyph").setAttribute("href", site === "youtube" || site === "bilibili" ? "#i-play" : "#i-globe");
    const status = byId("page-status");
    status.dataset.state = duration !== null ? "detected" : "";
    status.textContent = translate(duration !== null ? "videoDetected" : pageURL ? "canInspect" : "noPageLink");
}

function updatePage(current, measuredDuration) {
    const previous = pageURL;
    page = current || {};
    pageURL = videoURL(page.url);
    duration = measuredDuration;
    if (pageURL !== previous) {
        authorize.checked = false;
        if (!edited || videoURL(url.value) === previous) {
            url.value = pageURL || "";
            edited = false;
        }
    }
    refreshPage();
    updateForm();
}

async function readPage() {
    const revision = ++reading;
    let [current] = await extension.tabs.query({active: true, currentWindow: true});
    if (!current?.url) {
        const [focused] = await extension.tabs.query({active: true, lastFocusedWindow: true});
        current = focused?.url || !current ? focused : current;
    }
    if (revision !== reading) return;
    updatePage(current, null);
    if (!current?.id) return;
    try {
        const result = await extension.scripting.executeScript({target: {tabId: current.id}, func: () => {
            const video = document.querySelector("video");
            const duration = video && Number.isFinite(video.duration) && video.duration > 0 ? video.duration : null;
            return {url: location.href, title: document.title, duration};
        }});
        const metadata = result[0]?.result;
        if (metadata && revision === reading) {
            updatePage({...current, url: metadata.url, title: metadata.title}, metadata.duration);
        }
    } catch {
        // Metadata of a restricted or unready page is optional.
    }
}

function currentTasks() {
    const links = selectedMode === 0 ? [videoURL(url.value)].filter(Boolean)
        : batchRows(input.value).filter(row => row.status === "valid").map(row => row.url);
    return links.map(link => ({action: "download", mode: operation.value, url: link, version: protocol}));
}

function renderBatch() {
    const rows = batchRows(input.value);
    // Two lines to start, one more per link, up to six (then it scrolls).
    const lines = input.value.split(String.fromCharCode(10)).length;
    input.rows = Math.min(6, Math.max(2, lines + 1));
    const counts = {valid: 0, invalid: 0, duplicate: 0};
    const list = byId("items");
    const fragment = document.createDocumentFragment();
    for (const row of rows) {
        counts[row.status]++;
        const line = document.createElement("li");
        line.dataset.kind = row.status;
        const text = document.createElement("span");
        text.className = "row-url";
        text.textContent = row.text;
        text.title = row.text;
        const status = document.createElement("span");
        status.className = "row-status";
        status.textContent = translate(row.status);
        const remove = document.createElement("button");
        remove.className = "quiet";
        remove.type = "button";
        remove.textContent = "×";
        remove.setAttribute("aria-label", translate("remove", {line: row.index + 1}));
        remove.addEventListener("click", () => {
            const lines = input.value.split(/\r?\n/);
            lines.splice(row.index, 1);
            input.value = lines.join("\n");
            renderBatch();
            updateForm();
        });
        line.append(text, status, remove);
        fragment.append(line);
    }
    list.replaceChildren(fragment);
    list.hidden = !rows.length;
    byId("batch-count").textContent = translate("batchCounts", counts);
}

function updateForm() {
    const tasks = currentTasks();
    const eligible = !!(pageURL && supportedAuth[siteType(pageURL)] && tasks.some(task => task.url === pageURL));
    const compatible = (connection === "connected" || connection === "legacyConnected")
        && supportedModes.includes(operation.value);
    authorize.disabled = busy || !eligible || !compatible;
    if (!eligible) authorize.checked = false;
    byId("auth-note").textContent = translate(eligible && selectedMode === 1 ? "authorizeBatch" : "authorizeHint");
    send.disabled = busy || !compatible || !tasks.length || tasks.length > MAX_BATCH;
    if (tasks.length > MAX_BATCH) showFeedback("tooMany", {count: MAX_BATCH}, true);
    else if (feedback.key === "tooMany") showFeedback("");
}

function showFeedback(key, args = {}, error = false) {
    feedback = {key, args, error};
    const banner = byId("feedback");
    banner.hidden = !key;
    banner.textContent = key ? translate(key, args) : "";
    banner.dataset.tone = error ? "error" : "";
}

function renderConnection() {
    byId("connection").dataset.state = connection === "legacyConnected" ? "connected" : connection;
    byId("status").textContent = translate(connection);
}

function browserName() {
    // The desktop install window shows which browser last reached it.
    if (globalThis.browser?.runtime) return "Firefox";
    const brands = (navigator.userAgentData?.brands || []).map(item => item.brand);
    if (navigator.brave || brands.includes("Brave")) return "Brave";
    if (brands.includes("Microsoft Edge") || / Edg\//.test(navigator.userAgent)) return "Edge";
    return "Chrome";
}

async function testConnection() {
    byId("test").disabled = true;
    connection = "checking";
    renderConnection();
    updateForm();
    try {
        const reply = await native({action: "ping", browser: browserName()});
        protocol = 1;
        supportedModes = LEGACY_MODES;
        if (!reply?.ok) connection = nativeError(reply?.code);
        else if (reply.protocol === 2 && Array.isArray(reply.modes)) {
            protocol = 2;
            supportedModes = MODES.filter(mode => reply.modes.includes(mode));
            connection = "connected";
        } else connection = reply.protocol == null || reply.protocol === 1 ? "legacyConnected" : "incompatible";
    } catch {
        connection = "unavailable";
    } finally {
        byId("test").disabled = false;
        for (const tile of tiles) tile.disabled = !supportedModes.includes(tile.dataset.value);
        if (!supportedModes.includes(operation.value)) chooseOperation(supportedModes[0] || "both");
        renderConnection();
        updateForm();
    }
}

async function refreshAuthorizationPermissions() {
    const revision = ++permissionCheck;
    try {
        const granted = await extension.permissions.getAll();
        const entries = await Promise.all(Object.entries(supportedAuth).map(async ([site, permission]) => {
            const requested = {permissions: ["cookies"], origins: [permission.origin]};
            if (Array.isArray(granted.data_collection)) {
                requested.data_collection = ["authenticationInfo", "websiteContent"];
            }
            return [site, {requested, allowed: await extension.permissions.contains(requested)}];
        }));
        if (revision === permissionCheck) authorizationPermissions = Object.fromEntries(entries);
    } catch {
        if (revision === permissionCheck) authorizationPermissions = {};
    }
}

async function attachSiteAuthorization(tasks) {
    const target = pageURL;
    const tabId = page.id;
    const site = siteType(target);
    const permission = supportedAuth[site];
    const task = tasks.find(item => item.url === target);
    if (!permission || !task || tabId == null) return "pageChanged";
    const check = authorizationPermissions[site];
    try {
        // Firefox needs the first request in the click handler, before any await.
        if (!check) return "authPermissionError";
        if (!check.allowed && !await extension.permissions.request(check.requested)) return "declined";
    } catch {
        return "authPermissionError";
    }
    try {
        const current = await extension.tabs.get(tabId);
        if (videoURL(current.url) !== target) return "pageChanged";
        let storeId = current.cookieStoreId;
        if (!storeId) {
            const stores = await extension.cookies.getAllCookieStores();
            storeId = stores.find(item => item.tabIds?.includes(tabId))?.id;
        }
        if (!storeId && current.incognito) return "noAuth";
        const store = storeId ? {storeId} : {};
        let cookies = videoCookies(await extension.cookies.getAll({url: target, ...store}), target, permission.names);
        if (!cookies.length) {
            cookies = videoCookies(await extension.cookies.getAll({domain: permission.domain, ...store}),
                target, permission.names);
        }
        if (page.id !== tabId || videoURL((await extension.tabs.get(tabId)).url) !== target) return "pageChanged";
        if (!cookies.length) return "noAuth";
        task.cookies = cookies;
        return "";
    } catch {
        return "authReadError";
    }
}

function showJob(job) {
    if (!job) return;
    busy = job.status === "running";
    if (busy) showFeedback("queueProgress", {done: job.accepted + job.failed, total: job.total});
    else if (job.failed) {
        const reasons = Object.keys(job.errors ?? {}).map(code => translate(nativeError(code))).join(" · ");
        showFeedback(reasons ? "queuePartialReasons" : "queuePartial",
            {accepted: job.accepted, failed: job.failed, reasons}, true);
    }
    else {
        showFeedback("queueDone", {accepted: job.accepted});
        send.dataset.state = "done";
        setTimeout(() => { delete send.dataset.state; }, 1900);
    }
    updateForm();
}

async function submit() {
    const tasks = currentTasks();
    if (send.disabled || busy || !tasks.length || tasks.length > MAX_BATCH) return;
    const useAuth = authorize.checked && !authorize.disabled;
    busy = true;
    updateForm();
    try {
        if (useAuth) {
            const error = await attachSiteAuthorization(tasks);
            if (error) {
                showFeedback(error, {}, true);
                busy = false;
                return;
            }
        }
        const result = await extension.runtime.sendMessage({kind: "helper-submit", tasks});
        if (result?.job) showJob(result.job);
        else {
            busy = false;
            showFeedback("unavailable", {}, true);
        }
    } catch {
        busy = false;
        showFeedback("unavailable", {}, true);
    } finally {
        authorize.checked = false;
        updateForm();
    }
}

locale.addEventListener("change", () => { savePreferences(); void loadLanguage(); });
theme.addEventListener("change", () => { applyTheme(); savePreferences(); });
swap.addEventListener("click", () => {
    chooseMode(1 - selectedMode, true);
    (selectedMode === 0 ? url : input).focus();
});
tiles.forEach(tile => {
    tile.addEventListener("click", () => { chooseOperation(tile.dataset.value); savePreferences(); updateForm(); });
    tile.addEventListener("keydown", event => {
        const step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[event.key];
        if (!step) return;
        event.preventDefault();
        const enabled = tiles.filter(item => !item.disabled);
        const index = enabled.indexOf(tile);
        if (index < 0) return;
        const next = enabled[(index + step + enabled.length) % enabled.length];
        chooseOperation(next.dataset.value);
        savePreferences();
        updateForm();
        next.focus();
    });
});
more.addEventListener("click", event => { event.stopPropagation(); toggleMenu(); });
menu.addEventListener("click", event => event.stopPropagation());
document.addEventListener("click", () => { if (!menu.hidden) toggleMenu(false); });
document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !menu.hidden) { toggleMenu(false); more.focus(); }
});
url.addEventListener("input", () => { edited = true; authorize.checked = false; updateForm(); });
url.addEventListener("keydown", event => { if (event.key === "Enter") void submit(); });
input.addEventListener("input", () => { authorize.checked = false; renderBatch(); updateForm(); });
byId("paste").addEventListener("click", async () => {
    try {
        if (!await extension.permissions.request({permissions: ["clipboardRead"]})) throw new Error();
        const value = await navigator.clipboard.readText();
        const links = value.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
        input.value = [input.value.trim(), ...links].filter(Boolean).join("\n").slice(0, input.maxLength);
        renderBatch();
        updateForm();
    } catch {
        input.focus();
        showFeedback("pasteFallback");
    }
});
send.addEventListener("click", () => void submit());
byId("test").addEventListener("click", () => void testConnection());
extension.tabs.onUpdated.addListener((id, change) => {
    if (id === page.id && (change.url || change.title || change.status === "complete")) void readPage();
});
extension.tabs.onActivated.addListener(() => void readPage());
extension.storage.onChanged.addListener((changes, area) => {
    if (area === "session" && changes.helperJob) showJob(changes.helperJob.newValue);
});

extension.permissions.onAdded.addListener(() => void refreshAuthorizationPermissions());
extension.permissions.onRemoved.addListener(() => void refreshAuthorizationPermissions());
await refreshAuthorizationPermissions();
const settings = await extension.storage.local.get(["helperLocale", "helperTheme", "helperOperation"]);
if (["en", "zh_CN", "zh_TW"].includes(settings.helperLocale)) locale.value = settings.helperLocale;
if (["dark", "light"].includes(settings.helperTheme)) theme.value = settings.helperTheme;
chooseOperation(MODES.includes(settings.helperOperation) ? settings.helperOperation : "both");
applyTheme();
chooseMode(0);
await loadLanguage();
void readPage();
void testConnection();
const result = await extension.runtime.sendMessage({kind: "helper-progress"}).catch(() => null);
if (result?.job) showJob(result.job);
