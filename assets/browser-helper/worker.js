// SPDX-License-Identifier: GPL-3.0-only
import {extension, LEGACY_MODES, MAX_BATCH, MODES, native, nativeError, tr, videoURL} from "./common.js";

let activeJob = null;

extension.runtime.onInstalled.addListener(async () => {
    await extension.contextMenus.removeAll();
    extension.contextMenus.create({id: "link", title: tr("menuLink"), contexts: ["link"],
        targetUrlPatterns: ["http://*/*", "https://*/*"]});
    extension.contextMenus.create({id: "selection", title: tr("menuSelection"), contexts: ["selection"]});
});

async function run(tasks, progress) {
    try {
        for (const task of tasks) {
            let error;
            try {
                const reply = await native(task);
                if (reply?.ok) progress.accepted++;
                else error = nativeError(reply?.code);
            } catch {
                error = "unavailable";
            } finally {
                delete task.cookies;
            }
            if (error) {
                progress.failed++;
                progress.errors[error] = (progress.errors[error] ?? 0) + 1;
            }
            await extension.storage.session.set({helperJob: progress});
        }
    } finally {
        progress.status = "done";
        activeJob = null;
        await extension.storage.session.set({helperJob: progress});
    }
}

extension.runtime.onMessage.addListener((message, sender, respond) => {
    if (sender.id !== extension.runtime.id || sender.url !== extension.runtime.getURL("popup.html")) return false;
    if (message.kind === "helper-progress") {
        if (activeJob) {
            respond({job: activeJob});
            return false;
        }
        extension.storage.session.get("helperJob").then(
            result => respond({job: result.helperJob ?? null}), () => respond({job: null}));
        return true;
    }
    if (message.kind !== "helper-submit" || !Array.isArray(message.tasks) || !message.tasks.length
            || message.tasks.length > MAX_BATCH || !message.tasks.every(task => task?.action === "download"
                && [1, 2].includes(task.version ?? 1)
                && (task.version === 2 ? MODES : LEGACY_MODES).includes(task.mode)
                && typeof task.url === "string" && videoURL(task.url) === task.url)) return false;
    if (activeJob !== null) {
        respond({job: activeJob});
        return false;
    }
    const progress = {status: "running", total: message.tasks.length, accepted: 0, failed: 0, errors: {}};
    activeJob = progress;
    respond({job: progress});
    void run(message.tasks, progress).catch(() => { activeJob = null; });
    return false;
});

extension.contextMenus.onClicked.addListener(async (info, tab) => {
    const url = videoURL(info.menuItemId === "link" ? info.linkUrl : info.selectionText);
    let feedback = "invalid";
    if (url) {
        try {
            const reply = await native({action: "download", mode: "both", url});
            feedback = reply?.ok ? "queued" : nativeError(reply?.code);
        } catch {
            feedback = "unavailable";
        }
    }
    const tabId = tab?.id;
    if (tabId == null) return;
    await extension.action.setTitle({tabId, title: tr(feedback)});
    await extension.action.setBadgeText({tabId, text: feedback === "queued" ? "✓" : "!"});
});
