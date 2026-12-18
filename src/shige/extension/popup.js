/* 弹窗逻辑：当前页/全部标签页采集、缩略图网格、双击单图下载、勾选批量下载。 */
const $ = (id) => document.getElementById(id);
let images = [];

function renderImages(list) {
  images = list || [];
  const grid = $('grid');
  grid.innerHTML = '';
  $('btn-download').disabled = images.length === 0;
  $('stat').textContent = images.length ? `共 ${images.length} 张图片` : '尚未采集';
  $('sel').textContent = '';
  if (!images.length) {
    grid.innerHTML = '<div class="empty" style="grid-column:1/-1">没有发现图片</div>';
    return;
  }
  images.forEach((url, i) => {
    const cell = document.createElement('div');
    cell.className = 'cell';
    const img = document.createElement('img');
    img.src = url;
    img.loading = 'lazy';
    img.title = url;
    const chk = document.createElement('input');
    chk.type = 'checkbox';
    chk.className = 'chk';
    chk.checked = true;
    chk.addEventListener('change', updateSel);
    const dl = document.createElement('button');
    dl.className = 'dl';
    dl.textContent = '↓';
    dl.title = '下载这张图';
    dl.addEventListener('click', (e) => { e.stopPropagation(); downloadOne(url); });
    cell.addEventListener('dblclick', () => downloadOne(url));
    cell.appendChild(img);
    cell.appendChild(chk);
    cell.appendChild(dl);
    grid.appendChild(cell);
  });
  updateSel();
}

function updateSel() {
  const total = document.querySelectorAll('.cell .chk').length;
  const checked = document.querySelectorAll('.cell .chk:checked').length;
  $('sel').textContent = total ? `已选 ${checked}/${total}` : '';
  $('btn-toggle').textContent = checked === total && total > 0 ? '取消全选' : '全选';
  $('btn-download').disabled = checked === 0;
}

function downloadOne(url) {
  chrome.runtime.sendMessage({ type: 'download_image', url }, (res) => {
    if (!res || !res.ok) {
      chrome.downloads.download({ url, saveAs: false });
    }
  });
}

$('btn-current').addEventListener('click', () => {
  $('stat').textContent = '采集中…';
  chrome.runtime.sendMessage({ type: 'collect_current' }, (res) => {
    const item = res && res.item;
    if (!item) { $('stat').textContent = '采集失败：请刷新页面重试'; return; }
    renderImages(item.images || []);
  });
});

$('btn-all').addEventListener('click', () => {
  $('stat').textContent = '采集中…';
  chrome.runtime.sendMessage({ type: 'collect_all' }, (res) => {
    const items = (res && res.items) || [];
    const all = [];
    for (const it of items) for (const u of (it.images || [])) if (!all.includes(u)) all.push(u);
    renderImages(all);
  });
});

$('btn-download').addEventListener('click', async () => {
  const checks = Array.from(document.querySelectorAll('.cell .chk'));
  let n = 0;
  checks.forEach((chk, i) => {
    if (chk.checked && images[i]) { downloadOne(images[i]); n += 1; }
  });
  $('stat').textContent = `已开始下载 ${n} 张`;
});

$('btn-toggle').addEventListener('click', () => {
  const checks = Array.from(document.querySelectorAll('.cell .chk'));
  const allChecked = checks.length > 0 && checks.every((c) => c.checked);
  checks.forEach((c) => { c.checked = !allChecked; });
  updateSel();
});

chrome.runtime.sendMessage({ type: 'get_last' }, (res) => {
  const last = (res && res.lastCollect) || [];
  if (last.length && last[0].images) renderImages(last[0].images);
  else { $('stat').textContent = '尚未采集'; }
});
