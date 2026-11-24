const token = document.querySelector('meta[name="bookgen-token"]').content;

const state = {
  bootstrap: null,
  project: null,
  structure: null,
  sheet: null,
  jobTimer: null,
  epubBase64: null,
  levels: {},
  categories: {},
};

const $ = (id) => document.getElementById(id);
const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[ch]));

function toast(message, isError = false) {
  const node = $('toast');
  node.textContent = message;
  node.className = `toast show${isError ? ' error' : ''}`;
  clearTimeout(node._timer);
  node._timer = setTimeout(() => { node.className = 'toast'; }, 4200);
}

async function call(path, { method = 'GET', body } = {}) {
  const response = await fetch(path, {
    method,
    headers: { 'X-Bookgen-Token': token, 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = {};
  try { data = await response.json(); } catch { data = { ok: false, error: response.statusText }; }
  return { status: response.status, data };
}

async function api(path, options) {
  const { status, data } = await call(path, options);
  if (status >= 400) {
    const error = new Error(data.error || (data.errors || []).map((item) => item.message).join('；') || '请求失败');
    error.data = data;
    throw error;
  }
  return data;
}

/* ---------- tabs ---------- */

document.querySelectorAll('#tabs button').forEach((button) => {
  button.addEventListener('click', () => {
    document.querySelectorAll('#tabs button').forEach((item) => item.classList.toggle('active', item === button));
    document.querySelectorAll('.tab').forEach((tab) => tab.classList.toggle('active', tab.id === `tab-${button.dataset.tab}`));
    if (button.dataset.tab === 'structure') loadStructure();
    if (button.dataset.tab === 'review') loadUnitList();
    if (button.dataset.tab === 'pack') { loadProject(); loadLint(); }
  });
});

/* ---------- bootstrap ---------- */

async function bootstrap() {
  const data = await api('/api/bootstrap');
  state.bootstrap = data;
  state.levels = data.levels;
  state.categories = data.categories;

  $('initLevel').innerHTML = Object.entries(data.levels)
    .map(([level, words]) => `<option value="${level}"${level === 'B1' ? ' selected' : ''}>${level} · 约 ${words} 词/单元</option>`)
    .join('');
  $('initCategory').innerHTML = Object.entries(data.categories)
    .map(([id, item]) => `<option value="${id}"${id === 'other' ? ' selected' : ''}>${esc(item.zh)}</option>`)
    .join('');

  $('cfgBaseUrl').value = data.config.baseUrl;
  $('cfgModel').value = data.config.model;
  $('keyState').textContent = data.config.hasKey ? '已保存 key' : '未保存 key';

  fillProjects(data.projects);
  syncLicenseForm();
  if (state.project) {
    loadProject();
    loadStructure();
  }
}

function fillProjects(projects) {
  const select = $('projectSelect');
  select.innerHTML = '<option value="">— 选择工程 —</option>' + projects
    .map((item) => `<option value="${esc(item.name)}">${esc(item.title?.zh || item.bookId || item.name)} · ${esc(item.level || '')}</option>`)
    .join('');
  if (state.project) select.value = state.project;
  else if (projects.length) {
    select.value = projects[0].name;
    state.project = projects[0].name;
  }
}

async function refreshProjects() {
  const data = await api('/api/projects');
  fillProjects(data.projects);
  if (state.project) loadProject();
}

/* ---------- import ---------- */

function slug(value) {
  return String(value || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
}

function syncLicenseForm() {
  const kind = $('initLicense').value;
  $('pdRow').classList.toggle('hidden', kind !== 'public-domain');
  const note = {
    'personal-use': '自备文本，仅限个人使用；此包不能分享。',
    'permission': '写明授权方与授权范围。',
    'public-domain': '写明底本版本与公版依据；地区用逗号分隔。',
    'original': '你可选填一句来源说明。',
  }[kind];
  $('licenseNotice').textContent = note || '';
  $('licenseNotice').className = `notice${kind === 'personal-use' ? ' warn' : ''}`;
  if (!$('initLicenseNote').value.trim()) {
    $('initLicenseNote').value = kind === 'personal-use' ? '自备文本，仅限个人使用。' : '';
  }
}

$('initLicense').addEventListener('change', syncLicenseForm);

$('initFile').addEventListener('change', async (event) => {
  const file = event.target.files?.[0];
  if (!file) return;
  if (file.name.toLowerCase().endsWith('.epub')) {
    const reader = new FileReader();
    reader.onload = () => {
      state.epubBase64 = reader.result;
      $('initText').value = '';
      toast('EPUB 已载入，创建时会解析章节与段落');
    };
    reader.readAsDataURL(file);
    if (!$('initTitleEn').value) $('initTitleEn').value = file.name.replace(/\.epub$/i, '').replace(/[-_]+/g, ' ');
    return;
  }
  state.epubBase64 = null;
  $('initText').value = await file.text();
  if (!$('initTitleEn').value) $('initTitleEn').value = file.name.replace(/\.[^.]+$/, '').replace(/[-_]+/g, ' ');
});

$('createBook').addEventListener('click', async () => {
  const text = $('initText').value.trim();
  if (!text && !state.epubBase64) { toast('先粘贴文本或选择 EPUB', true); return; }
  const titleEn = $('initTitleEn').value.trim() || 'Untitled';
  const name = $('initName').value.trim() || slug(titleEn);
  try {
    const result = await api('/api/init', {
      method: 'POST',
      body: {
        project: name,
        text,
        epubBase64: state.epubBase64,
        titleEn,
        titleZh: $('initTitleZh').value.trim(),
        author: $('initAuthor').value.trim() || 'Unknown',
        creator: $('initCreator').value.trim() || 'Pagelence user',
        level: $('initLevel').value,
        category: $('initCategory').value,
        licenseType: $('initLicense').value,
        licenseNote: $('initLicenseNote').value.trim(),
        publicDomain: $('initPublicDomain').value.trim(),
        sourceUrl: $('initSourceUrl').value.trim(),
      },
    });
    state.project = name;
    state.epubBase64 = null;
    await refreshProjects();
    await loadStructure();
    toast(`已建工程：${result.units} 个单元，${result.words} 词`);
    document.querySelector('#tabs button[data-tab="structure"]').click();
  } catch (error) {
    toast(error.message, true);
  }
});

/* ---------- public-domain lookup ---------- */

$('lookupButton').addEventListener('click', lookupBooks);

async function lookupBooks() {
  const query = $('lookupQuery').value.trim();
  if (!query) { toast('输入书名或作者', true); return; }
  $('lookupResults').textContent = '查询中…';
  try {
    const data = await api(`/api/lookup?q=${encodeURIComponent(query)}`);
    if (!data.results.length) {
      $('lookupResults').innerHTML = '<div class="notice warn">公版库里没有匹配项。请提供自己的文本，或换一个书名。</div>';
      return;
    }
    $('lookupResults').innerHTML = data.results.map((book) => `
      <div class="row between lookup-item">
        <div>
          <strong>${esc(book.title)}</strong>
          <div class="muted">${esc((book.authors || []).join(', ') || '佚名')} · Gutenberg #${esc(book.id)}</div>
        </div>
        <button class="ghost fetch-btn" data-id="${esc(book.id)}" data-title="${esc(book.title)}">下载正文</button>
      </div>`).join('');
  } catch (error) {
    $('lookupResults').innerHTML = `<div class="notice warn">${esc(error.message)}</div>`;
  }
}

$('lookupResults').addEventListener('click', async (event) => {
  const button = event.target.closest('.fetch-btn');
  if (!button) return;
  button.disabled = true;
  button.textContent = '下载中…';
  try {
    const data = await api('/api/fetch', { method: 'POST', body: { gutenbergId: Number(button.dataset.id) } });
    $('initText').value = data.text;
    state.epubBase64 = null;
    if (!$('initTitleEn').value) $('initTitleEn').value = data.title || '';
    if (!$('initAuthor').value) $('initAuthor').value = (data.authors || []).join(', ');
    $('initLicense').value = 'public-domain';
    $('initPublicDomain').value = 'US';
    $('initLicenseNote').value = data.license.note;
    syncLicenseForm();
    toast(`已填入 ${data.title}（${Math.round(data.sizeBytes / 1024)} KB）`);
  } catch (error) {
    toast(error.message, true);
    button.disabled = false;
    button.textContent = '下载正文';
  }
});

/* ---------- project / structure ---------- */

$('projectSelect').addEventListener('change', () => {
  state.project = $('projectSelect').value || null;
  if (state.project) { loadProject(); loadStructure(); }
});
$('refreshProject').addEventListener('click', refreshProjects);
$('reloadStructure').addEventListener('click', loadStructure);

async function loadProject() {
  if (!state.project) return;
  try {
    const data = await api(`/api/project?project=${encodeURIComponent(state.project)}`);
    $('projectStatus').textContent = [
      `书名：${data.title?.zh || ''} / ${data.title?.en || ''}`,
      `等级：${data.level} · ${data.wordCount} 词 · ${data.totalUnits} 个单元`,
      `完整度：${data.completeUnits}/${data.totalUnits}（${data.contentStatus}）`,
      data.package?.exists ? `包：${(data.package.sizeBytes / 1024).toFixed(1)} KB，已生成` : '包：尚未生成',
      data.gaps.length ? `缺口单元：${data.gaps.length}` : '缺口：无',
    ].join('\n');
  } catch (error) {
    $('projectStatus').textContent = error.message;
  }
}

async function loadStructure() {
  if (!state.project) return;
  try {
    const data = await api(`/api/structure?project=${encodeURIComponent(state.project)}`);
    state.structure = data;
    const units = data.chapters.flatMap((chapter) => chapter.units);
    const words = units.reduce((sum, unit) => sum + unit.words, 0);
    $('structureSummary').textContent = `${data.chapters.length} 章 · ${units.length} 个单元 · ${words} 词`;
    $('structureBody').innerHTML = data.chapters.map((chapter) => `
      <h3>${esc(chapter.title.zh)} <span class="muted">${esc(chapter.title.en)}</span></h3>
      <table>
        <thead><tr><th>单元</th><th>词数</th><th>句数</th><th>缺口</th></tr></thead>
        <tbody>
          ${chapter.units.map((unit) => `
            <tr>
              <td><code>${esc(unit.id)}</code></td>
              <td class="num">${unit.words}</td>
              <td class="num">${unit.sentences}</td>
              <td>${unit.gaps.length ? unit.gaps.map((gap) => `<span class="badge warn">${esc(gap)}</span>`).join('') : '<span class="badge ok">完整</span>'}</td>
            </tr>`).join('')}
        </tbody>
      </table>`).join('');
    fillUnitSelect(units);
  } catch (error) {
    $('structureBody').textContent = error.message;
  }
}

function fillUnitSelect(units) {
  const select = $('unitSelect');
  const current = select.value;
  select.innerHTML = units.map((unit) => `
    <option value="${esc(unit.id)}">${esc(unit.id)} · ${unit.words} 词${unit.gaps.length ? ' · 缺 ' + unit.gaps.length : ''}</option>
  `).join('');
  if (current) select.value = current;
}

/* ---------- config / generation ---------- */

$('saveConfig').addEventListener('click', async () => {
  try {
    await api('/api/config', {
      method: 'POST',
      body: {
        baseUrl: $('cfgBaseUrl').value.trim(),
        model: $('cfgModel').value.trim(),
        apiKey: $('cfgKey').value.trim(),
      },
    });
    $('cfgKey').value = '';
    $('keyState').textContent = '已保存';
    toast('接口设置已保存');
  } catch (error) { toast(error.message, true); }
});

$('startJob').addEventListener('click', async () => {
  if (!state.project) { toast('先选择工程', true); return; }
  try {
    await api('/api/generate', {
      method: 'POST',
      body: {
        project: state.project,
        mode: $('genMode').value,
        baseUrl: $('cfgBaseUrl').value.trim(),
        model: $('cfgModel').value.trim(),
        apiKey: $('cfgKey').value.trim(),
      },
    });
    $('cfgKey').value = '';
    startPolling();
  } catch (error) { toast(error.message, true); }
});

$('cancelJob').addEventListener('click', async () => {
  await call('/api/job/cancel', { method: 'POST', body: {} });
  toast('已请求取消');
});

function startPolling() {
  clearInterval(state.jobTimer);
  state.jobTimer = setInterval(pollJob, 900);
  pollJob();
}

async function pollJob() {
  const { data: job } = await call('/api/job');
  const total = job.total || 0;
  const done = job.done || 0;
  $('jobBar').style.width = total ? `${Math.min(100, Math.round(((done + (job.failed || 0)) / total) * 100))}%` : '0%';
  const labels = {
    idle: '空闲', queued: '排队中', running: '生成中', done: '完成',
    'done-with-errors': '完成（有失败）', cancelled: '已取消', error: '出错',
  };
  $('jobState').textContent = `${labels[job.state] || job.state}${total ? ` · ${done}/${total}` : ''}${job.current ? ` · ${job.current}` : ''}`;
  $('jobErrors').textContent = (job.errors || []).map((item) => `${item.unitId}: ${(item.errors || []).map((error) => error.message).join('；')}`).join('\n');
  if (!['queued', 'running'].includes(job.state)) {
    clearInterval(state.jobTimer);
    if (job.result?.package) {
      toast('生成完成，已自动打包');
    }
    await loadProject();
    await loadStructure();
    if (job.state === 'done-with-errors') toast('部分单元失败，详见生成页', true);
  }
}

/* ---------- review ---------- */

$('loadUnit').addEventListener('click', loadUnit);
$('unitSelect').addEventListener('change', loadUnit);

async function loadUnitList() {
  if (!state.structure) await loadStructure();
  if (state.structure) fillUnitSelect(state.structure.chapters.flatMap((chapter) => chapter.units));
}

async function loadUnit() {
  const unit = $('unitSelect').value;
  if (!state.project || !unit) return;
  try {
    const sheet = await api(`/api/unit?project=${encodeURIComponent(state.project)}&unit=${encodeURIComponent(unit)}`);
    state.sheet = sheet;
    const existing = sheet.data.existing || {};
    $('unitGaps').textContent = sheet.gaps.length ? `缺口：${sheet.gaps.join('、')}` : '本单元内容完整';
    $('unitTitleZh').value = existing.title?.zh || '';
    $('unitTitleEn').value = existing.title?.en || '';
    $('unitIntroZh').value = existing.introduction?.zh || '';
    $('unitIntroEn').value = existing.introduction?.en || '';
    const translations = existing.sentences || {};
    $('sentenceRows').innerHTML = sheet.data.sentences.map((sentence) => `
      <div class="sentence" data-i="${sentence.i}">
        <div class="idx">${sentence.i}</div>
        <div class="src">${esc(sentence.text)}</div>
        <textarea rows="2" placeholder="中文句译">${esc(translations[String(sentence.i)] || '')}</textarea>
      </div>`).join('');
    $('unitHints').value = JSON.stringify(existing.hints || [], null, 2);
    $('unitQuiz').value = JSON.stringify(existing.quiz || [], null, 2);
    $('unitGrammar').value = JSON.stringify(existing.grammar || {}, null, 2);
    $('unitSaveState').textContent = '';
  } catch (error) { toast(error.message, true); }
}

$('saveUnit').addEventListener('click', async () => {
  if (!state.sheet) { toast('先载入一个单元', true); return; }
  const unitId = state.sheet.unitId;
  let hints, quiz, grammar;
  try {
    hints = JSON.parse($('unitHints').value || '[]');
    quiz = JSON.parse($('unitQuiz').value || '[]');
    grammar = $('unitGrammar').value.trim() ? JSON.parse($('unitGrammar').value) : undefined;
  } catch (error) { toast(`JSON 格式有误：${error.message}`, true); return; }

  const draft = {
    unitId,
    sentences: [...document.querySelectorAll('.sentence')]
      .map((row) => ({ i: Number(row.dataset.i), zh: row.querySelector('textarea').value.trim() }))
      .filter((item) => item.zh),
    hints,
    quiz,
  };
  if (grammar && Object.keys(grammar).length) draft.grammar = grammar;
  const titleZh = $('unitTitleZh').value.trim();
  const titleEn = $('unitTitleEn').value.trim();
  if (titleZh || titleEn) draft.title = { zh: titleZh, en: titleEn };
  const introZh = $('unitIntroZh').value.trim();
  const introEn = $('unitIntroEn').value.trim();
  if (introZh || introEn) draft.introduction = { zh: introZh, en: introEn };

  const { status, data } = await call('/api/unit', {
    method: 'POST',
    body: { project: state.project, unit: unitId, draft },
  });
  if (status >= 400) {
    $('unitSaveState').textContent = '';
    toast((data.errors || []).map((error) => error.message).join('；') || data.error || '保存失败', true);
    return;
  }
  $('unitSaveState').textContent = data.gaps.length ? `已保存；剩余缺口：${data.gaps.join('、')}` : '已保存，本单元完整';
  await loadStructure();
  await loadProject();
});

/* ---------- lint / regen / share ---------- */

$('lintButton').addEventListener('click', loadLint);

async function loadLint() {
  if (!state.project) return;
  try {
    const report = await api(`/api/lint?project=${encodeURIComponent(state.project)}`);
    $('lintReport').classList.remove('hidden');
    $('lintReport').textContent = [
      `${report.completeUnits}/${report.units} 个单元完整`,
      `提示 ${report.counts.hintCount} 条，其中与词典重复 ${report.counts.hintOverlap} 条`,
      ...report.issues.slice(0, 40).map((issue) => `· [${issue.severity}] ${issue.unitId} ${issue.message}`),
    ].join('\n');
  } catch (error) {
    $('lintReport').classList.remove('hidden');
    $('lintReport').textContent = error.message;
  }
}

$('regenUnit').addEventListener('click', async () => {
  if (!state.project || !state.sheet) { toast('先载入一个单元', true); return; }
  try {
    await api('/api/generate', {
      method: 'POST',
      body: {
        project: state.project,
        unit: state.sheet.unitId,
        mode: 'gaps',
        baseUrl: $('cfgBaseUrl').value.trim(),
        model: $('cfgModel').value.trim(),
        apiKey: $('cfgKey').value.trim(),
      },
    });
    $('cfgKey').value = '';
    toast(`已开始重新生成 ${state.sheet.unitId}`);
    document.querySelector('#tabs button[data-tab="generate"]').click();
    startPolling();
  } catch (error) { toast(error.message, true); }
});

$('shareButton').addEventListener('click', async () => {
  if (!state.project) { toast('先选择工程', true); return; }
  try {
    const result = await api('/api/share', {
      method: 'POST',
      body: {
        project: state.project,
        urlBase: $('shareUrlBase').value.trim(),
        allowPermission: $('sharePermission').checked,
        minStatus: $('packMin').value,
      },
    });
    $('shareResult').innerHTML = `
      <div class="notice">已写入 <code>${esc(result.catalog)}</code><br>
      包：<code>${esc(result.package)}</code><br>
      URL：<code>${esc(result.entry.url)}</code></div>`;
    toast('分享目录已更新');
  } catch (error) {
    $('shareResult').innerHTML = `<div class="notice warn">${esc(error.message)}</div>`;
  }
});

/* ---------- pack ---------- */

$('packButton').addEventListener('click', async () => {
  if (!state.project) { toast('先选择工程', true); return; }
  try {
    const result = await api('/api/pack', {
      method: 'POST',
      body: { project: state.project, minStatus: $('packMin').value },
    });
    $('packResult').innerHTML = `
      <div class="notice">已生成：<code>${esc(result.package)}</code><br>
      ${(result.sizeBytes / 1024).toFixed(1)} KB · sha256 <code>${esc(result.sha256)}</code></div>
      <button id="downloadPack" class="primary">下载 .pagelence</button>`;
    $('downloadPack').addEventListener('click', downloadPack);
    toast('打包完成');
    loadProject();
  } catch (error) {
    $('packResult').innerHTML = `<div class="notice warn">${esc(error.message)}</div>`;
  }
});

async function downloadPack() {
  const response = await fetch(`/api/download?project=${encodeURIComponent(state.project)}&token=${token}`);
  if (!response.ok) { toast('下载失败', true); return; }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `${state.project}.pagelence`;
  link.click();
  URL.revokeObjectURL(url);
}

bootstrap().catch((error) => toast(error.message, true));
