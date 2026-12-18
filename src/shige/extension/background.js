/* 拾格 · SHIGE 采集助手 —— 后台服务脚本（MV3）
 * 职责：
 *  1. 右键菜单「采集图片到拾格」「采集选中文字到拾格」；
 *  2. Alt+X 抓取当前窗口所有标签页的图片；
 *  3. 把采集结果发给本地桌面客户端（如正在监听），或保存到扩展存储供弹窗查看。
 */
const LOCAL_ENDPOINT = 'http://127.0.0.1:56595/api/collect';
const MAX_IMAGES = 200;

// ---------- 工具：向本地客户端推送 ----------
async function pushToDesktop(payload) {
  try {
    const res = await fetch(LOCAL_ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return res.ok;
  } catch (_) {
    return false;
  }
}

// ---------- 工具：注入采集脚本 ----------
async function collectFromTab(tab) {
  if (!tab || !tab.id) return null;
  try {
    const [injection] = await chrome.scripting.executeScript({
      target: { tabId: tab.id, allFrames: true },
      files: ['content/collect.js'],
    });
    const result = injection && injection.result;
    if (!result) return null;
    return {
      url: tab.url || '',
      title: tab.title || result.title || '',
      text: result.text || '',
      images: result.images || [],
    };
  } catch (_) {
    return null;
  }
}

async function collectAllTabs() {
  const tabs = await chrome.tabs.query({ currentWindow: true });
  const items = [];
  for (const tab of tabs) {
    if (!tab.url || !/^https?:/i.test(tab.url)) continue;
    const item = await collectFromTab(tab);
    if (item) items.push(item);
  }
  return items;
}

async function saveToStorage(items) {
  try {
    const prev = (await chrome.storage.local.get('lastCollect')).lastCollect || [];
    const merged = [...items, ...prev].slice(0, 50);
    await chrome.storage.local.set({ lastCollect: merged, lastCollectAt: Date.now() });
  } catch (_) {}
}

// ---------- 右键菜单 ----------
function createMenus() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: 'shige-collect-page',
      title: '采集当前页到拾格',
      contexts: ['page', 'selection'],
    });
    chrome.contextMenus.create({
      id: 'shige-collect-image',
      title: '采集这张图片到拾格',
      contexts: ['image'],
    });
  });
}

chrome.runtime.onInstalled.addListener(createMenus);
chrome.runtime.onStartup.addListener(createMenus);

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === 'shige-collect-image') {
    const payload = {
      source: 'context-menu-image',
      url: (tab && tab.url) || '',
      title: (tab && tab.title) || '',
      images: [info.srcUrl],
      text: '',
    };
    const ok = await pushToDesktop(payload);
    await saveToStorage([payload]);
    return;
  }
  if (info.menuItemId === 'shige-collect-page') {
    const item = await collectFromTab(tab) || {
      url: (tab && tab.url) || '',
      title: (tab && tab.title) || '',
      text: info.selectionText || '',
      images: [],
    };
    if (info.selectionText) item.text = info.selectionText;
    const payload = { source: 'context-menu-page', ...item };
    await pushToDesktop(payload);
    await saveToStorage([payload]);
  }
});

// ---------- 快捷键 ----------
chrome.commands.onCommand.addListener(async (command) => {
  if (command === 'grab_all_tabs') {
    const items = await collectAllTabs();
    for (const item of items) {
      await pushToDesktop({ source: 'all-tabs', ...item });
    }
    await saveToStorage(items);
    const count = items.reduce((n, it) => n + (it.images ? it.images.length : 0), 0);
    try {
      await chrome.action.setBadgeText({ text: String(count) });
      await chrome.action.setBadgeBackgroundColor({ color: '#F19A1B' });
    } catch (_) {}
  } else if (command === 'collect_page') {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const item = await collectFromTab(tab);
    if (item) {
      await pushToDesktop({ source: 'shortcut', ...item });
      await saveToStorage([item]);
    }
  }
});

// ---------- 弹窗消息 ----------
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  (async () => {
    if (!msg || !msg.type) return sendResponse({ ok: false });
    if (msg.type === 'collect_current') {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const item = await collectFromTab(tab);
      if (item) {
        await pushToDesktop({ source: 'popup', ...item });
        await saveToStorage([item]);
      }
      sendResponse({ ok: !!item, item });
    } else if (msg.type === 'collect_all') {
      const items = await collectAllTabs();
      for (const item of items) {
        await pushToDesktop({ source: 'popup-all', ...item });
      }
      await saveToStorage(items);
      sendResponse({ ok: true, items });
    } else if (msg.type === 'collect_images') {
      const payload = {
        source: 'popup-images',
        url: msg.url || '',
        title: msg.title || '',
        text: '',
        images: (msg.images || []).slice(0, MAX_IMAGES),
      };
      await saveToStorage([payload]);
      sendResponse({ ok: true, count: payload.images.length });
    } else if (msg.type === 'download_image') {
      try {
        await chrome.downloads.download({ url: msg.url, saveAs: false });
        sendResponse({ ok: true });
      } catch (e) {
        sendResponse({ ok: false, error: String(e) });
      }
    } else if (msg.type === 'get_last') {
      const data = await chrome.storage.local.get(['lastCollect', 'lastCollectAt']);
      sendResponse({ ok: true, ...data });
    } else {
      sendResponse({ ok: false });
    }
  })();
  return true;
});
