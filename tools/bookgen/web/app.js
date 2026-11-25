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
const slug = (value) => String(value || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'book';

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
    if (button.dataset.tab === 'generate') loadProject();
  });
});

/* ---------- bootstrap ---------- */

async function bootstrap() {
  const data = await api('/api/bootstrap');
  state.bootstrap = data;
  state.levels = data.levels;
  state.categories = data.categories;

  $('wizCategory').innerHTML = Object.entries(data.categories)
    .map(([id, item]) => `<option value="${id}"${id === 'other' ? ' selected' : ''}>${esc(item.zh)}</option>`)
    .join('');
  $('wizLevel').innerHTML = '<option value="">请选择，或点自动评估</option>' + Object.entries(data.levels)
    .map(([level, words]) => `<option value="${level}">${level} · 约 ${words} 词/单元</option>`)
    .join('');
  $('wizCefr').innerHTML = '<option value="">未填</option>' + Object.keys(data.levels)
    .map((level) => `<option value="${level}">${level}</option>`)
    .join('');

  $('cfgBaseUrl').value = data.config.baseUrl;
  $('cfgModel').value = data.config.model;
  $('cfgProxy').value = data.config.proxy || '';
  $('keyState').textContent = data.config.hasKey ? '已保存 key' : '未保存 key';

  fillProjects(data.projects);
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
}

async function refreshProjects() {
  const data = await api('/api/projects');
  fillProjects(data.projects);
  if (state.project) loadProject();
}

/* ---------- guided wizard ---------- */

const wiz = {
  step: 'type',
  kind: null,
  text: '',
  epubBase64: null,
  fileKind: null,
  titleZh: '',
  titleEn: '',
  author: '',
  descZh: '',
  descEn: '',
  category: 'other',
  creator: '',
  creatorLicense: 'CC-BY-SA-4.0',
  level: '',
};

const KIND_LABELS = {
  publication: '出版物',
  nonpublication: '非出版物',
};

function showWizard(step) {
  const order = ['type', 'source', 'meta', 'rights', 'finish'];
  wiz.step = step;
  document.querySelectorAll('#wizardSteps li').forEach((item) => {
    item.classList.toggle('active', item.dataset.step === step);
    item.classList.toggle('done', order.indexOf(item.dataset.step) < order.indexOf(step));
  });
  document.querySelectorAll('.wizard-panel').forEach((panel) => {
    panel.classList.toggle('hidden', panel.dataset.panel !== step);
  });
  if (step === 'finish') renderSummary();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function wizSetKind(kind) {
  wiz.kind = kind;
  wiz.text = '';
  wiz.epubBase64 = null;
  wiz.fileKind = null;
  wiz.titleZh = '';
  wiz.titleEn = '';
  wiz.author = '';
  wiz.descZh = '';
  wiz.descEn = '';
  wiz.category = kind === 'nonpublication' ? 'other' : 'literature';
  wiz.level = '';
  wiz.creatorLicense = 'CC-BY-SA-4.0';

  $('wizKindBadge').textContent = KIND_LABELS[kind];
  $('pubMetaSearch').classList.toggle('hidden', kind !== 'publication');
  $('fileHint').textContent = kind === 'publication'
    ? '上传你下载的 EPUB / TXT / Markdown。正文不会上传到网络；书名、作者可联网补，也可以手填。'
    : '上传 EPUB / TXT / Markdown。书名、作者、权利等全部由你填写。';
  $('wizFile').value = '';
  $('wizFileState').textContent = '';
  $('wizMetaHint').textContent = '';
  $('wizMetaResults').innerHTML = '';
  $('wizSourceNote').value = '';
  $('wizSourceCustomName').value = '';
  $('wizSourceCustomUrl').value = '';
  $('wizSourceNext').disabled = true;
  showWizard('source');
}

function fillMetaFields() {
  $('wizTitleEn').value = wiz.titleEn;
  $('wizTitleZh').value = wiz.titleZh;
  $('wizAuthor').value = wiz.author;
  $('wizDescZh').value = wiz.descZh;
  $('wizDescEn').value = wiz.descEn;
  $('wizCategory').value = wiz.category || 'other';
}

function handleWizardFile(file) {
  if (!file) return;
  const lower = file.name.toLowerCase();
  if (lower.endsWith('.epub')) {
    const reader = new FileReader();
    reader.onload = () => {
      wiz.epubBase64 = reader.result;
      wiz.text = '';
      wiz.fileKind = 'epub';
      $('wizFileState').textContent = `已载入 EPUB：${file.name}`;
      $('wizSourceNext').disabled = false;
      if (!wiz.titleEn) wiz.titleEn = file.name.replace(/\.epub$/i, '').replace(/[-_]+/g, ' ');
      fillMetaFields();
      if (wiz.kind === 'publication') $('wizMetaHint').textContent = '可点下方「查书目」补全作者与年份，也可以直接下一步手填。';
    };
    reader.readAsDataURL(file);
    return;
  }
  if (lower.endsWith('.txt') || lower.endsWith('.md')) {
    file.text().then((text) => {
      wiz.text = text;
      wiz.epubBase64 = null;
      wiz.fileKind = 'text';
      $('wizFileState').textContent = `已载入文本：${file.name}（${text.length} 字符）`;
      $('wizSourceNext').disabled = false;
      if (!wiz.titleEn) wiz.titleEn = file.name.replace(/\.[^.]+$/, '').replace(/[-_]+/g, ' ');
      fillMetaFields();
      if (wiz.kind === 'publication') $('wizMetaHint').textContent = '可点下方「查书目」补全作者与年份，也可以直接下一步手填。';
    });
    return;
  }
  toast('只支持 EPUB / TXT / Markdown', true);
}

async function wizMetadataSearch() {
  const query = $('wizMetaQuery').value.trim();
  if (!query) { toast('输入书名', true); return; }
  $('wizMetaResults').textContent = '查询中…';
  try {
    const data = await api(`/api/metadata?q=${encodeURIComponent(query)}`);
    if (!data.results.length) {
      $('wizMetaResults').innerHTML = '<div class="notice warn">没有匹配项，手动填写即可。</div>';
      return;
    }
    $('wizMetaResults').innerHTML = data.results.map((item, index) => `
      <div class="meta-result" data-meta="${index}">
        <div>
          <strong>${esc(item.title)}</strong>
          <div class="muted">${item.source === 'wikidata' ? 'Wikidata' : 'OpenLibrary'} · ${ esc((item.authors || []).join(', ') || '佚名') }${item.firstPublishYear ? ' · ' + item.firstPublishYear : ''}</div>
        </div>
        <button class="ghost" data-pick="${index}">用这本</button>
      </div>`).join('');
    $('wizMetaResults')._results = data.results;
  $('wizMetaSelected').classList.add('hidden');
  } catch (error) {
    $('wizMetaResults').innerHTML = `<div class="notice warn">${esc(error.message)}</div>`;
  }
}

function configureRights() {
  $('wizCreator').value = wiz.creator;
  $('wizCreatorLicense').value = wiz.creatorLicense;
  toggleCreatorExtra();

  const options = wiz.kind === 'publication'
    ? [['personal-use', '自用'], ['permission', '已获授权'], ['public-domain', '公版'], ['custom', '自定义']]
    : [['original', '原创'], ['personal-use', '自用'], ['public-domain', '公版'], ['permission', '已获授权'], ['custom', '自定义']];
  const select = $('wizSourceType');
  select.innerHTML = options.map(([value, label]) => `<option value="${value}">${esc(label)}</option>`).join('');
  select.value = wiz.kind === 'publication' ? 'personal-use' : 'original';
  updateSourceRights();
  $('wizLevel').value = wiz.level || '';
  $('wizLevelNote').textContent = '';
  showWizard('rights');
}

function toggleCreatorExtra() {
  const kind = $('wizCreatorLicense').value;
  $('wizCreatorExtra').classList.toggle('hidden', !['custom', 'all-rights-reserved'].includes(kind));
  $('wizCreatorName').placeholder = kind === 'all-rights-reserved' ? '保留所有权利（可留空）' : '许可名称，例如：仅限个人学习';
}

function updateSourceRights() {
  const kind = $('wizSourceType').value;
  $('wizSourceRegionRow').classList.toggle('hidden', kind !== 'public-domain');
  $('wizSourceCustomRow').classList.toggle('hidden', kind !== 'custom');
  const needsNote = ['permission', 'personal-use', 'original', 'custom'].includes(kind);
  $('wizSourceNoteRow').classList.toggle('hidden', !needsNote);

  const note = $('wizSourceNote');
  const defaults = {
    'personal-use': wiz.kind === 'publication' ? '自备出版物，仅限个人使用。' : '自备文本，仅限个人使用。',
    permission: '授权方：……；授权范围：……',
    original: '本人原创。',
    custom: '说明这份文本的权利依据。',
    'public-domain': '',
  };
  note.placeholder = defaults[kind] || '';
  if (!note.value.trim() && kind !== 'custom') note.value = defaults[kind] || '';
}

function selectedContentMode() {
  return document.querySelector('input[name="contentMode"]:checked')?.value || 'complete';
}

function publisherFor() {
  return wiz.kind === 'publication' ? '用户自备出版物' : '用户自备文本';
}

function renderSummary() {
  const creator = $('wizCreator').value.trim() || '（未填）';
  const sourceType = $('wizSourceType').value;
  const creatorLicense = $('wizCreatorLicense').value;
  $('wizSummary').textContent = [
    `类型：${KIND_LABELS[wiz.kind]}`,
    `制作方式：${selectedContentMode() === 'readable' ? '只要能读' : '完整版'}`,
    `来源：上传的${wiz.fileKind === 'epub' ? ' EPUB' : '文本'}`,
    `书名：${wiz.titleZh || wiz.titleEn} / ${wiz.titleEn}`,
    `作者：${wiz.author || '（未填）'}`,
    `制作者：${creator}`,
    `分类：${$('wizCategory').selectedOptions[0]?.textContent || wiz.category}`,
    `等级：${$('wizLevel').value || '（未选）'}`,
    `原书权利：${sourceType}${$('wizSourceNote').value.trim() ? ' · ' + $('wizSourceNote').value.trim() : ''}`,
    `书籍包许可：${creatorLicense}`,
    `正文：${wiz.text ? wiz.text.length + ' 字符' : 'EPUB 文件'}`,
  ].join('\n');
  if (!$('wizProjectName').value) $('wizProjectName').value = slug(wiz.titleEn || wiz.titleZh || 'book');
}

async function createFromWizard() {
  if (!wiz.kind) { toast('先选择类型', true); return; }
  if (!wiz.text && !wiz.epubBase64) { toast('还没有载入书籍文件', true); return; }
  if (!wiz.titleEn.trim()) { toast('英文书名不能为空', true); return; }
  const project = $('wizProjectName').value.trim() || slug(wiz.titleEn);

  wiz.creator = $('wizCreator').value.trim();
  wiz.creatorLicense = $('wizCreatorLicense').value;
  wiz.level = $('wizLevel').value;
  if (!wiz.level) { toast('请选择等级，或点「自动评估并推荐」', true); return; }
  wiz.titleEn = $('wizTitleEn').value.trim();
  wiz.titleZh = $('wizTitleZh').value.trim();
  wiz.author = $('wizAuthor').value.trim() || 'Unknown';
  wiz.descZh = $('wizDescZh').value.trim();
  wiz.descEn = $('wizDescEn').value.trim();
  wiz.category = $('wizCategory').value;

  const payload = {
    project,
    text: wiz.text,
    epubBase64: wiz.epubBase64,
    titleEn: wiz.titleEn,
    titleZh: wiz.titleZh,
    author: wiz.author,
    creator: wiz.creator || 'Pagelence user',
    level: wiz.level,
    category: wiz.category,
    descriptionZh: wiz.descZh,
    descriptionEn: wiz.descEn,
    sourceType: $('wizSourceType').value,
    sourceRegions: $('wizSourceRegions').value,
    sourceNote: $('wizSourceNote').value,
    sourceCustomName: $('wizSourceCustomName').value,
    sourceCustomUrl: $('wizSourceCustomUrl').value,
    sourcePublisher: publisherFor(),
    bookSourceNote: '用户自备文件，经 bookgen WebUI 创建。',
    creatorLicense: wiz.creatorLicense,
    creatorLicenseName: $('wizCreatorName').value,
    creatorLicenseUrl: $('wizCreatorUrl').value,
    creatorLicenseText: $('wizCreatorText').value,
    contentMode: selectedContentMode(),
    inputName: wiz.fileKind === 'epub' ? 'epub upload' : 'text upload',
  };

  $('wizCreate').disabled = true;
  $('wizCreate').textContent = '创建中…';
  try {
    await api('/api/init', { method: 'POST', body: payload });
    state.project = project;
    await refreshProjects();
    await loadStructure();
    if (payload.contentMode === 'readable') {
      await autoPack('readable', project);
      document.querySelector('#tabs button[data-tab="pack"]').click();
      toast('可读版工程已建好，包已生成');
    } else {
      toast('工程已创建，先核对结构');
      document.querySelector('#tabs button[data-tab="structure"]').click();
    }
  } catch (error) {
    toast(error.message, true);
  } finally {
    $('wizCreate').disabled = false;
    $('wizCreate').textContent = '创建工程';
  }
}

document.querySelectorAll('.choice').forEach((button) => {
  button.addEventListener('click', () => wizSetKind(button.dataset.kind));
});

document.querySelectorAll('[data-back]').forEach((button) => {
  button.addEventListener('click', () => showWizard(button.dataset.back));
});

$('wizFile').addEventListener('change', (event) => handleWizardFile(event.target.files?.[0]));

$('wizMetaBtn').addEventListener('click', wizMetadataSearch);
$('wizMetaQuery').addEventListener('keydown', (event) => { if (event.key === 'Enter') wizMetadataSearch(); });
$('wizMetaResults').addEventListener('click', (event) => {
  const row = event.target.closest('[data-meta]');
  if (!row) return;
  const item = $('wizMetaResults')._results?.[Number(row.dataset.meta)];
  if (!item) return;
  wiz.titleEn = item.title || wiz.titleEn;
  if ((item.authors || []).length) wiz.author = item.authors.join(', ');
  if (item.titleZh) wiz.titleZh = item.titleZh;
  if (item.description) wiz.descEn = item.description;
  if (item.descriptionZh) wiz.descZh = item.descriptionZh;
  fillMetaFields();
  document.querySelectorAll('#wizMetaResults .meta-result').forEach((node) => {
    node.classList.toggle('selected', node === row);
  });
  const picked = $('wizMetaSelected');
  picked.classList.remove('hidden');
  picked.textContent = [
    `已选中：${item.title}${item.titleZh ? ' / ' + item.titleZh : ''}${item.authors?.length ? ' · ' + item.authors.join(', ') : ''}${item.firstPublishYear ? ' · ' + item.firstPublishYear : ''}`,
    '书名、作者与能查到的简介已填入，可继续手改。',
    (!wiz.text && !wiz.epubBase64) ? '还需要先上传书籍文件，才能点「下一步」。' : '点「下一步」核对书目。',
  ].join(' ');
  $('wizMetaHint').textContent = `已从 ${item.source === 'wikidata' ? 'Wikidata' : 'OpenLibrary'} 带入书目，可直接修改。`;
});

$('wizSourceNext').addEventListener('click', () => {
  if (!wiz.text && !wiz.epubBase64) { toast('还没有载入书籍文件', true); return; }
  wiz.titleEn = $('wizTitleEn').value.trim() || wiz.titleEn;
  wiz.titleZh = $('wizTitleZh').value.trim() || wiz.titleZh;
  wiz.author = $('wizAuthor').value.trim() || wiz.author;
  wiz.descZh = $('wizDescZh').value.trim() || wiz.descZh;
  wiz.descEn = $('wizDescEn').value.trim() || wiz.descEn;
  fillMetaFields();
  showWizard('meta');
});

$('wizMetaNext').addEventListener('click', () => {
  wiz.titleEn = $('wizTitleEn').value.trim();
  wiz.titleZh = $('wizTitleZh').value.trim();
  wiz.author = $('wizAuthor').value.trim();
  wiz.descZh = $('wizDescZh').value.trim();
  wiz.descEn = $('wizDescEn').value.trim();
  wiz.category = $('wizCategory').value;
  if (!wiz.titleEn) { toast('英文书名不能为空', true); return; }
  configureRights();
});

$('wizCreatorLicense').addEventListener('change', toggleCreatorExtra);
$('wizSourceType').addEventListener('change', updateSourceRights);
$('wizRightsNext').addEventListener('click', () => {
  wiz.creator = $('wizCreator').value.trim();
  wiz.level = $('wizLevel').value;
  if (!wiz.level) { toast('请选择等级，或点「自动评估并推荐」', true); return; }
  showWizard('finish');
});

$('wizRecommend').addEventListener('click', async () => {
  if (!wiz.text && !wiz.epubBase64) { toast('先载入书籍文件', true); return; }
  $('wizRecommend').disabled = true;
  $('wizLevelNote').textContent = '评估中…';
  try {
    const useAI = Boolean(state.bootstrap?.config?.hasKey);
    const data = await api('/api/level', {
      method: 'POST',
      body: {
        text: wiz.text,
        epubBase64: wiz.epubBase64,
        useAI,
        lexile: Number($('wizLexile').value) || null,
        atos: Number($('wizAtos').value) || null,
        cefrLabel: $('wizCefr').value || null,
        grade: Number($('wizGrade').value) || null,
      },
    });
    wiz.level = data.level;
    $('wizLevel').value = data.level;
    $('wizLevelNote').textContent =
      `${data.source === 'ai' ? 'AI 判定' : '综合评估'}：${data.reason}${data.note ? '（' + data.note + '）' : ''}`;
  } catch (error) {
    $('wizLevelNote').textContent = error.message;
  } finally {
    $('wizRecommend').disabled = false;
  }
});

$('wizCreate').addEventListener('click', createFromWizard);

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
      `制作方式：${data.contentMode === 'readable' ? '只要能读' : '完整版'}`,
      data.package?.exists ? `包：${(data.package.sizeBytes / 1024).toFixed(1)} KB，已生成` : '包：尚未生成',
      data.gaps.length ? `缺口单元：${data.gaps.length}` : '缺口：无',
    ].join('\n');
    const readable = data.contentMode === 'readable';
    $('modeBanner').classList.toggle('hidden', !readable);
    $('modeBanner').textContent = readable
      ? '这是「只要能读」工程：不需要生成学习内容，直接到打包页生成 .pagelence。'
      : '';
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
    const saved = await api('/api/config', {
      method: 'POST',
      body: {
        baseUrl: $('cfgBaseUrl').value.trim(),
        model: $('cfgModel').value.trim(),
        apiKey: $('cfgKey').value.trim(),
        proxy: $('cfgProxy').value.trim(),
      },
    });
    if (state.bootstrap) state.bootstrap.config = saved.config;
    $('cfgKey').value = '';
    $('keyState').textContent = saved.config.hasKey ? '已保存 key' : '未保存 key';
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
        proxy: $('cfgProxy').value.trim(),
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
        proxy: $('cfgProxy').value.trim(),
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

function renderPackResult(result) {
  $('packResult').innerHTML = `
    <div class="notice">已生成：<code>${esc(result.package)}</code><br>
    ${(result.sizeBytes / 1024).toFixed(1)} KB · sha256 <code>${esc(result.sha256)}</code></div>
    <button id="downloadPack" class="primary">下载 .pagelence</button>`;
  $('downloadPack').addEventListener('click', downloadPack);
}

async function autoPack(minStatus = 'complete', project = null) {
  const target = project || state.project;
  if (!target) throw new Error('先选择工程');
  const result = await api('/api/pack', {
    method: 'POST',
    body: { project: target, minStatus },
  });
  renderPackResult(result);
  await loadProject();
  return result;
}

$('packButton').addEventListener('click', async () => {
  if (!state.project) { toast('先选择工程', true); return; }
  try {
    await autoPack($('packMin').value, state.project);
    toast('打包完成');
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
