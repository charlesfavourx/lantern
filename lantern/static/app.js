'use strict';
const $ = selector => document.querySelector(selector);
const state = {
  status: '', offset: 0, limit: 10, token: '', busy: false, refreshAgain: false,
  selected: null, detailRequest: 0, detailSignature: '', jobs: null, query: ''
};
const examples = {
  sum: {values: [10, 20, 30]}, digest: {text: 'Small systems, clear decisions.'},
  flaky: {failures: 2}, wait: {seconds: 8}
};
const labels = {pending: 'Waiting', running: 'Running', done: 'Completed', dead: 'Dead letter'};
const marks = {sum: 'Σ', digest: '#', flaky: '↻', wait: '◷'};
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g,
  char => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[char]));
const age = timestamp => {
  const seconds = Math.max(0, Math.floor(Date.now() / 1000 - timestamp));
  return seconds < 60 ? `${seconds}s ago` : seconds < 3600
    ? `${Math.floor(seconds / 60)}m ago` : `${Math.floor(seconds / 3600)}h ago`;
};
const duration = seconds => seconds < 60 ? `${Math.floor(seconds)}s`
  : seconds < 3600 ? `${Math.floor(seconds / 60)}m` : `${Math.floor(seconds / 3600)}h`;

function notify(message, bad = false) {
  const box = $('#notice');
  box.textContent = message;
  box.classList.toggle('bad', bad);
  box.hidden = false;
}

async function api(path, options = {}) {
  const response = await fetch(path, {...options, headers: {
    'Content-Type': 'application/json', ...(state.token ? {Authorization: `Bearer ${state.token}`} : {})
  }});
  const data = await response.json();
  if (!response.ok) {
    if (response.status === 401 && !$('#token-dialog').open) $('#token-dialog').showModal();
    throw new Error(data.error || `Request failed (${response.status})`);
  }
  return data;
}

function openCompose() {
  $('#form-error').textContent = '';
  $('#compose').showModal();
}
$('#new-job').onclick = openCompose;
$('#empty-create').onclick = openCompose;
document.querySelectorAll('[data-close]').forEach(button => {
  button.onclick = () => {
    if (button.dataset.close === 'details') {
      state.selected = null;
      state.detailRequest++;
    }
    $('#' + button.dataset.close).close();
  };
});
$('#kind').onchange = () => { $('#payload').value = JSON.stringify(examples[$('#kind').value], null, 2); };

function selectStatus(status) {
  state.status = status;
  state.offset = 0;
  document.querySelectorAll('[data-status]').forEach(button => {
    const selected = button.dataset.status === status;
    button.classList.toggle('selected', selected);
    button.setAttribute('aria-pressed', String(selected));
  });
}
document.querySelectorAll('[data-status]').forEach(button => {
  button.setAttribute('aria-pressed', String(button.dataset.status === state.status));
  button.onclick = () => { selectStatus(button.dataset.status); refresh(); };
});
$('#refresh').onclick = () => refresh();
$('#prev').onclick = () => { state.offset = Math.max(0, state.offset - state.limit); refresh(); };
$('#next').onclick = () => { state.offset += state.limit; refresh(); };
$('#job-search').oninput = () => {
  state.query = $('#job-search').value.trim().toLowerCase();
  if (state.jobs) renderJobs(state.jobs);
};
document.querySelectorAll('nav a[href^="#"]').forEach(link => link.onclick = () => {
  document.querySelectorAll('nav a').forEach(item => item.classList.toggle('active', item === link));
});
$('#access').onclick = () => $('#token-dialog').showModal();
$('#token-form').onsubmit = event => {
  event.preventDefault();
  state.token = $('#token').value;
  $('#token').value = '';
  $('#token-dialog').close();
  $('#notice').hidden = true;
  refresh();
};

$('#job-form').onsubmit = async event => {
  event.preventDefault();
  const button = $('#submit-job');
  button.disabled = true;
  try {
    const body = {
      kind: $('#kind').value, payload: JSON.parse($('#payload').value),
      priority: Number($('#priority').value), max_attempts: Number($('#attempts').value),
      delay: Number($('#delay').value)
    };
    if ($('#dedupe').value.trim()) body.dedupe_key = $('#dedupe').value.trim();
    const job = await api('/api/jobs', {method: 'POST', body: JSON.stringify(body)});
    $('#compose').close();
    selectStatus('');
    state.query = '';
    $('#job-search').value = '';
    notify(`Job ${job.id.slice(0, 8)} added to the queue.`);
    await refresh();
  } catch (error) {
    $('#form-error').textContent = error.message;
  } finally { button.disabled = false; }
};

$('#sample').onclick = async () => {
  const button = $('#sample');
  button.disabled = true;
  try {
    const job = await api('/api/jobs', {method: 'POST', body: JSON.stringify({
      kind: 'flaky', payload: {failures: 2}, max_attempts: 3
    })});
    selectStatus('');
    state.query = '';
    $('#job-search').value = '';
    notify('Recovery example queued. Its timeline will follow every attempt.');
    await refresh();
    await openDetails(job.id);
  } catch (error) { notify(error.message, true); }
  finally { button.disabled = false; }
};

async function openDetails(id) {
  state.selected = id;
  state.detailSignature = '';
  await updateDetails(id);
}
async function updateDetails(id) {
  const request = ++state.detailRequest;
  try {
    const job = await api('/api/jobs/' + id);
    if (state.selected !== id || request !== state.detailRequest) return;
    const signature = JSON.stringify(job);
    if (signature === state.detailSignature && $('#details').open) return;
    state.detailSignature = signature;
    const previousScroll = $('#details').open ? $('#details').scrollTop : 0;
    $('#detail-title').textContent = job.kind + ' job';
    const events = job.events.map(event => `<div class="event">
      <b>${escapeHTML(event.action.replaceAll('_', ' '))}</b>
      <small>${escapeHTML(new Date(event.at * 1000).toLocaleTimeString())}</small>
      ${event.detail ? `<p>${escapeHTML(event.detail)}</p>` : ''}</div>`).join('');
    $('#detail-body').innerHTML = `<div class="job-id">${escapeHTML(job.id)}</div>
      <div class="detail-meta"><span class="status ${escapeHTML(job.status)}">${escapeHTML(labels[job.status])}</span>
      <span>Attempt ${job.attempts} / ${job.max_attempts}</span><span>Priority ${job.priority}</span></div>
      ${job.status === 'dead' ? '<button id="replay" class="secondary">Replay with a fresh attempt budget ↗</button>' : ''}
      <section class="detail-section"><h3>Payload</h3><pre>${escapeHTML(JSON.stringify(job.payload, null, 2))}</pre></section>
      ${job.result !== null ? `<section class="detail-section"><h3>Result</h3><pre>${escapeHTML(JSON.stringify(job.result, null, 2))}</pre></section>` : ''}
      <section class="detail-section"><h3>Attempt history</h3>${events}</section>`;
    if ($('#replay')) $('#replay').onclick = async () => {
      const button = $('#replay');
      button.disabled = true;
      try {
        await api('/api/jobs/' + id + '/replay', {method: 'POST', body: '{}'});
        notify('Job replayed. Earlier attempts remain in its history.');
        if (state.selected === id) await updateDetails(id);
        await refresh();
      } catch (error) { notify(error.message, true); button.disabled = false; }
    };
    if (!$('#details').open) $('#details').showModal();
    $('#details').scrollTop = previousScroll;
  } catch (error) {
    if (state.selected === id) notify(error.message, true);
  }
}
$('#details').addEventListener('close', () => { state.selected = null; state.detailRequest++; });
$('#details').addEventListener('cancel', () => { state.selected = null; state.detailRequest++; });

function renderJobs(jobs) {
  const items = jobs.items.filter(job => !state.query || job.id.includes(state.query) || job.kind.toLowerCase().includes(state.query));
  const focusedJob = document.activeElement?.dataset.job;
  $('#jobs').innerHTML = items.map(job => `<tr><td>
    <div class="job-kind"><span class="handler-mark" aria-hidden="true">${escapeHTML(marks[job.kind] || '◇')}</span>${escapeHTML(job.kind)}</div>
    <div class="job-id">${escapeHTML(job.id.slice(0, 8))}…</div></td>
    <td><span class="status ${escapeHTML(job.status)}">${escapeHTML(labels[job.status])}</span></td>
    <td>${job.attempts} <span>/ ${job.max_attempts}</span></td><td>${escapeHTML(age(job.created_at))}</td>
    <td><button class="row-open" data-job="${escapeHTML(job.id)}" aria-label="Inspect ${escapeHTML(job.kind)} job ${escapeHTML(job.id.slice(0, 8))}">↗</button></td></tr>`).join('');
  document.querySelectorAll('[data-job]').forEach(button => {
    button.onclick = () => openDetails(button.dataset.job);
    if (focusedJob === button.dataset.job) button.focus({preventScroll: true});
  });
  $('#total').textContent = jobs.total;
  $('#empty').hidden = items.length > 0;
  $('#empty-title').textContent = state.query ? 'No matches on this page.' : state.status ? 'Nothing in this lane.' : 'A little quiet is a good thing.';
  $('#empty-description').textContent = state.query ? 'Try another handler or job ID, or move to another page.'
    : state.status ? 'Choose another status to see the rest of your queue.' : 'Create a job and follow its first attempt.';
  $('#empty-create').hidden = Boolean(state.query || state.status);
  $('#prev').disabled = state.offset === 0;
  $('#next').disabled = state.offset + state.limit >= jobs.total;
  $('#page-label').textContent = jobs.total ? `${state.offset + 1}–${Math.min(state.offset + state.limit, jobs.total)} of ${jobs.total} jobs${state.query ? ` · ${items.length} ${items.length === 1 ? 'match' : 'matches'}` : ''}` : 'No jobs in this view';
}

function renderOverview(overview) {
  const total = Object.values(overview.counts).reduce((a, b) => a + b, 0);
  for (const name of ['pending', 'running', 'done', 'dead']) {
    $('#' + name).textContent = overview.counts[name].toLocaleString();
    $('#meter-' + name).max = Math.max(total, 1);
    $('#meter-' + name).value = overview.counts[name];
    $('#meter-' + name).setAttribute('aria-label', `${labels[name]}: ${overview.counts[name]} of ${total} jobs`);
  }
  $('#pending-note').textContent = `${overview.ready} ready · ${overview.scheduled} scheduled`;
  $('#done-note').textContent = `${overview.completed_last_minute} completed in the last minute`;
  $('#queue-age').textContent = overview.ready ? duration(overview.oldest_ready_seconds) : 'Clear';
  $('#throughput').textContent = overview.completed_last_minute.toLocaleString();
  $('#queue-total').textContent = `${total.toLocaleString()} jobs`;
  const online = overview.workers.filter(worker => worker.online).length;
  $('#worker-count').textContent = `${online} online · ${overview.workers.length} recently registered`;
  $('#worker-list').innerHTML = overview.workers.length ? overview.workers.map(worker => `
    <div class="worker"><span class="worker-icon" aria-hidden="true">▤</span><div class="worker-info">
    <div class="worker-name">${escapeHTML(worker.id)}</div>
    <div class="worker-state">${worker.completed} completed · ${worker.failed} unsuccessful attempts</div></div>
    <span class="worker-badge ${worker.online ? '' : 'off'}">${worker.online ? escapeHTML(worker.state) : 'Offline'}</span></div>`).join('')
    : '<div class="worker"><div class="worker-info"><div class="worker-name">No workers registered</div><div class="worker-state">Start lantern.worker to process jobs.</div></div></div>';
}

async function refresh() {
  if (state.busy) { state.refreshAgain = true; return; }
  state.busy = true;
  const status = state.status, offset = state.offset;
  try {
    const [overview, jobs] = await Promise.all([
      api('/api/overview'), api(`/api/jobs?limit=${state.limit}&offset=${offset}${status ? '&status=' + status : ''}`)
    ]);
    renderOverview(overview);
    if (status === state.status && offset === state.offset) {
      state.jobs = jobs;
      renderJobs(jobs);
    } else state.refreshAgain = true;
    $('#connection').textContent = 'Connected';
    $('#led').classList.remove('off');
    $('#updated').textContent = 'Live · updated ' + new Date().toLocaleTimeString();
    if ($('#details').open && state.selected) await updateDetails(state.selected);
  } catch (error) {
    $('#connection').textContent = 'Disconnected';
    $('#led').classList.add('off');
    notify(error.message, true);
  } finally {
    state.busy = false;
    if (state.refreshAgain) { state.refreshAgain = false; queueMicrotask(refresh); }
  }
}
async function poll() { await refresh(); setTimeout(poll, 2500); }
poll();
